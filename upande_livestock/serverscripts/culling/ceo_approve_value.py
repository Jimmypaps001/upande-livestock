# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock CEO approves the sale value, which makes the invoice final."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from upande_livestock.serverscripts.common import culling, disposal_form
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run


@frappe.whitelist()
def ceo_approve_value(payload):
	"""Approve the price on the draft invoice (the form's "Approved value").

	Until this, Accounts cannot submit the invoice (Sales Invoice before_submit,
	common/culling.assert_invoice_may_submit). A price the CEO wants changed is
	sent back with reject_cull and raised again; the value is never edited here,
	so what he approves is exactly what the invoice says.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_ceo()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		culling.assert_at(doc, {culling.AWAITING_VALUE}, "have its value approved")
		state = disposal_form.invoice_state(doc.sales_invoice)
		if state["docstatus"] != 0:
			frappe.throw(_("Invoice {0} is not a draft any more.").format(doc.sales_invoice))
		nxt = culling.step_after(culling.SALE, culling.AWAITING_VALUE)
		doc.db_set({
			"custom_review_status": nxt, "custom_approved_value": state["grand_total"],
			"custom_value_approved_by": frappe.session.user, "custom_value_approved_on": now_datetime(),
		}, update_modified=False)
		# Now Accounts has an invoice they may submit: tell them.
		from upande_livestock.serverscripts.disposal.notify_accounts import notify_sale_invoice

		notify_sale_invoice(doc.animal, doc.animal, doc.customer, state["grand_total"], doc.sales_invoice)
		return {"ok": True, "name": name, "status": nxt, "approved_value": state["grand_total"]}

	return run(go, "livestock ceo_approve_value failed")
