# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""A manager's signature on an animal leaving."""

import frappe
from frappe import _
from frappe.utils import flt, today

from upande_livestock.serverscripts.common import culling, sale_invoice
from upande_livestock.serverscripts.common.gain import latest_weight
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run


@frappe.whitelist()
def approve_cull(payload):
	"""Approve a case, and settle the terms it cannot be posted without.

	A sale needs a buyer and a price at this point rather than at posting: the
	approval IS of those terms, and approving an unpriced sale would be signing
	a blank cheque for whoever posts it afterwards.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_manager()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))

		doc = frappe.get_doc("Livestock Disposal", name)
		culling.assert_at(doc, {culling.AWAITING_APPROVAL}, "approved")
		# A salvaged insurance case is sold exactly as a sale from here (buyer, draft invoice, CEO value...).
		salvage = doc.custom_cull_flow == culling.CLAIM and doc.get("custom_salvage")
		sale_flow = culling.SALE if salvage else doc.custom_cull_flow
		if doc.custom_cull_flow == culling.CLAIM and not salvage:
			frappe.throw(_("An insurance case has no buyer unless it is salvaged after the insurer confirms the death."))
		if sale_flow == culling.SALE and not (
				doc.get("custom_ceo_approved_on")
				and (salvage or doc.get("custom_vet_verdict") == "Fit for sale")):
			frappe.throw(_("A sale needs the CEO's approval for culling and the vet's verdict before a buyer "
			               "is agreed."))

		needs = culling.requires(sale_flow)
		changes = {
			"custom_review_status": culling.APPROVED,
			"custom_approved_by": frappe.session.user,
			"custom_approved_on": today(),
		}
		if needs["price"]:
			price = flt(d.get("sale_price") or doc.sale_price)
			customer = d.get("customer") or doc.customer
			if not customer:
				frappe.throw(_("Choose the buyer, a Customer, before approving the sale. A name typed in cannot be invoiced."))
			# The terms of the draft invoice are settled with the sale: what the form
			# chose wins, the rest is worked out, and anything the invoice would still
			# lack stops the approval rather than reaching Accounts half empty.
			given = {k: d.get(k) for k in sale_invoice.STORED if d.get(k) not in (None, "")}
			if not given:
				given = sale_invoice.from_disposal(doc)
			given = {k: v for k, v in given.items() if v}
			# Mutara's per-kg names (price_per_kg / exit_weight_kg) are the same idea as
			# Kaitet's basis and fold into it: a price per kg makes the basis "Per kg"
			# at that rate. FARM-TYPE: nothing here REQUIRES a price per kg — a dairy
			# sale stays "Per head" unless the form says otherwise; a beef farm's
			# per-kg default belongs to the farm-type setting, not to this endpoint.
			per_kg = flt(d.get("price_per_kg"))
			if per_kg > 0:
				given["price_basis"], given["rate"] = "Per kg", per_kg
			if given.get("price_basis") == "Per kg":
				given["rate"] = flt(given.get("rate")) or flt(doc.get("price_per_kg")) or None
				given["weight_kg"] = (
					flt(d.get("exit_weight_kg")) or flt(given.get("weight_kg")) or flt(doc.get("exit_weight_kg"))
					or latest_weight(doc.animal, doc.disposal_date) or None
				)
				given = {k: v for k, v in given.items() if v}
				if "rate" not in given:
					frappe.throw(_("Set the price per kg before approving the sale."))
			terms = sale_invoice.resolve_terms(
				doc.animal, customer, price if price > 0 else None, doc.disposal_date, **given
			)
			if not (price > 0 or terms["amount"] > 0):
				frappe.throw(_("Set the price she is being sold for before approving it."))
			price = terms["amount"]
			sale_invoice.assert_ready(terms)
			changes.update(sale_invoice.to_disposal(terms))
			if terms.get("price_basis") == "Per kg":
				# Keep Mutara's names in step: the forecast and the beef screens read them.
				changes["price_per_kg"] = flt(terms.get("rate"))
				changes["exit_weight_kg"] = flt(terms.get("weight_kg"))
			changes["sale_price"] = price
			changes["customer"] = customer
			changes["buyer_name"] = d.get("buyer_name") or frappe.db.get_value("Customer", customer, "customer_name")
			if d.get("buyer_contact"):
				changes["buyer_contact"] = d["buyer_contact"]
			else:
				contact = sale_invoice.customer_card(customer, terms["company"]) or {}
				if contact.get("mobile_no"):
					changes["buyer_contact"] = contact["mobile_no"]

		status = culling.APPROVED
		if needs["price"] and not doc.get("custom_is_backdated"):
			# THE INVOICE IS CREATED HERE (a draft), then waits for the CEO to approve its value.
			# A backdated sale posts no money, so it keeps the short route.
			from upande_livestock.serverscripts.common import disposal_flow

			si = disposal_flow.create_draft_invoice(doc, terms)
			changes["sales_invoice"] = si.name
			status = culling.step_after(culling.SALE, culling.AWAITING_APPROVAL)
		changes["custom_review_status"] = status
		doc.db_set(changes, update_modified=False)
		out = {"ok": True, "name": name, "status": status, "sales_invoice": changes.get("sales_invoice")}
		if status == culling.AWAITING_VALUE:
			# The CEO is asked for the value at once (email + bell), the last thing this step does.
			from upande_livestock.serverscripts.common import cull_mail, signing

			subject, body = cull_mail.value_request(doc)
			asked = signing.request_signature(doc, "custom_value_approved_by", culling.CEO_ROLE, subject, body)
			out.update({"told": asked["told"], "emailed": asked["emailed"], "mail_warning": asked["warning"]})
		return out

	return run(go, "livestock approve_cull failed")
