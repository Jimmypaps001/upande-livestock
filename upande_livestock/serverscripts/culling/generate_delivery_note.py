# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Make the Delivery Note (the Disposal Approval Form) once the invoice is paid."""

import frappe
from frappe import _

from upande_livestock.serverscripts.common import cull_mail, culling, disposal_flow, signing
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run


@frappe.whitelist()
def generate_delivery_note(payload):
	"""payload: case, manager_signature (the manager signs the form as it is made).

	Refused until the Sales Invoice is submitted AND paid. Creates ERPNext's
	Delivery Note from the invoice, fills the form, stores the manager's
	signature, and asks the CEO (email + Approvals page) to sign.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_manager()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		culling.assert_at(doc, {culling.AWAITING_PAYMENT}, "delivered")

		sig = d.get("manager_signature")
		if not signing.is_signature(sig):
			frappe.throw(_("Sign the disposal form as manager before sending it to the CEO."))
		dn = disposal_flow.make_delivery_note(doc)
		signing.record_signature(dn, "custom_manager_signature", sig)
		nxt = culling.step_after(culling.SALE, culling.AWAITING_PAYMENT)
		doc.db_set({"custom_delivery_note": dn.name, "custom_review_status": nxt}, update_modified=False)
		doc.custom_delivery_note = dn.name
		subject, body = cull_mail.signature_request(doc)
		asked = signing.request_signature(doc, "custom_ceo_signature", culling.CEO_ROLE, subject, body)
		return {"ok": True, "name": name, "status": nxt, "delivery_note": dn.name, "told": asked["told"],
		        "emailed": asked["emailed"], "mail_warning": asked["warning"]}

	return run(go, "livestock generate_delivery_note failed")
