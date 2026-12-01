# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What waits on the Livestock CEO: the Approvals page."""

from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import get_fullname

from upande_livestock.serverscripts.common import cull_trail, culling, disposal_form
from upande_livestock.serverscripts.common.envelope import guard_read, run

WAITING = (culling.AWAITING_CEO, culling.AWAITING_VALUE, culling.AWAITING_SIGNATURE)
ACTION = {
	culling.AWAITING_CEO: "approve_cull",
	culling.AWAITING_VALUE: "approve_value",
	culling.AWAITING_SIGNATURE: "sign_form",
}


@frappe.whitelist()
def ceo_approvals(payload=None):
	"""Animals proposed for culling, in the three places the CEO acts, each with her key stats.

	`stats` carries photo, age, lactation, yield, repro status, health, and
	`stats.finance` the daily cost against daily output with its breakdown.
	"""

	def go():
		guard_read("Livestock Disposal")
		rows = frappe.get_all(
			"Livestock Disposal", filters={"docstatus": 0, "custom_review_status": ["in", WAITING]},
			pluck="name", order_by="modified asc")
		items = []
		for name in rows:
			doc = frappe.get_doc("Livestock Disposal", name)
			item = cull_trail.summary(doc)
			item.update({
				"action": ACTION[doc.custom_review_status], "animal_name": doc.animal_name,
				"reason": doc.reason_details or doc.get("custom_evidence"), "evidence": doc.get("custom_evidence"),
				"buyer_name": doc.buyer_name, "sale_price": doc.sale_price, "flow": doc.custom_cull_flow,
				"has_delivery_note": bool(doc.get("custom_delivery_note")),
				"stats": disposal_form.key_stats(doc.animal),
				"proposed_by": get_fullname(doc.get("custom_sent_by")) if doc.get("custom_sent_by") else None,
				"proposed_on": str(doc.get("custom_sent_on")) if doc.get("custom_sent_on") else None,
				"links": links(doc),
			})
			items.append(item)
		return {"ok": True, "items": items,
		        "counts": {a: sum(1 for i in items if i["action"] == a) for a in ACTION.values()}}

	return run(go, "livestock ceo_approvals failed")


PRINT_FORMAT = "Disposal Approval Form"


def _form(doctype, name):
	"""A desk link relative to the page, so it opens on whichever host the CEO is using."""
	return f"/app/{frappe.scrub(doctype).replace('_', '-')}/{quote(str(name), safe='')}"


def links(doc):
	"""The records behind a case, each only when this user may open it (hide what a role cannot use)."""
	def may(doctype, name):
		return bool(name) and frappe.db.exists(doctype, name) and frappe.has_permission(doctype, "read", doc=name)

	out = []
	if may("Livestock Disposal", doc.name):
		out.append({"label": _("Case {0}").format(doc.name), "url": _form("Livestock Disposal", doc.name)})
	if may("Animal", doc.animal):
		out.append({"label": _("Animal record"), "url": _form("Animal", doc.animal)})
	if may("Sales Invoice", doc.get("sales_invoice")):
		out.append({"label": _("Invoice {0}").format(doc.sales_invoice),
		            "url": _form("Sales Invoice", doc.sales_invoice)})
	dn = doc.get("custom_delivery_note")
	if may("Delivery Note", dn):
		out.append({"label": _("Delivery note {0}").format(dn), "url": _form("Delivery Note", dn)})
		if frappe.db.exists("Print Format", PRINT_FORMAT):
			out.append({"label": _("Disposal approval form"), "url": "/printview?" + urlencode(
				{"doctype": "Delivery Note", "name": dn, "format": PRINT_FORMAT, "no_letterhead": 0})})
	claim = doc.get("custom_insurance_claim")
	if may("Insurance Claim", claim):
		out.append({"label": _("Insurance claim {0}").format(claim), "url": _form("Insurance Claim", claim)})
	return out
