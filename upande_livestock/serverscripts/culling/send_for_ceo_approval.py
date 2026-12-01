# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Send raised sale cases to the Livestock CEO, with one "Culling proposal" email, sent at once."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from upande_livestock.serverscripts.common import cull_mail, culling, signing
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run


@frappe.whitelist()
def send_for_ceo_approval(payload):
	"""payload: case (one name) or cases (a list). Moves each Draft sale to Awaiting CEO.

	One email for the lot, listing every proposed cow with her key stats, so the
	CEO reads one proposal rather than one message per animal. Nothing moves when
	nobody holds the CEO role (the email would have no reader).
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_manager()
		d = as_dict(payload)
		names = d.get("cases") or ([d["case"]] if d.get("case") else [])
		if not names:
			frappe.throw(_("Choose the case or cases to send."))
		docs = []
		for name in names:
			if not frappe.db.exists("Livestock Disposal", name):
				frappe.throw(_("{0} is not a cull case.").format(name))
			doc = frappe.get_doc("Livestock Disposal", name)
			if doc.custom_cull_flow not in culling.PROPOSED:
				frappe.throw(_("{0} is not a sale or an insurance disposal; only those go to the CEO.").format(name))
			culling.assert_at(doc, {culling.DRAFT}, "sent for approval")
			docs.append(doc)

		for doc in docs:
			doc.db_set({
				"custom_review_status": culling.step_after(doc.custom_cull_flow, culling.DRAFT),
				"custom_sent_by": frappe.session.user, "custom_sent_on": now_datetime(),
			}, update_modified=False)
		# The email leaves once these moves commit (common/notify_mail); no CEO holding the role
		# throws here and rolls the moves back.
		subject, body = cull_mail.proposal(docs)
		asked = signing.request_signature(docs[0], "custom_ceo_approved_by", culling.CEO_ROLE, subject, body)
		return {"ok": True, "sent": [x.name for x in docs], "status": culling.AWAITING_CEO,
		        "told": asked["told"], "emailed": asked["emailed"], "mail_warning": asked["warning"]}

	return run(go, "livestock send_for_ceo_approval failed")
