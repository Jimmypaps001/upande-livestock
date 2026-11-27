# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock CEO approves an animal for culling."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from upande_livestock.serverscripts.common import culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run


@frappe.whitelist()
def ceo_approve_cull(payload):
	"""Approve the case ("Confirm & approve for culling") and tag the animal.

	The tag is the Animal's "Approved for culling" check. The case then goes to
	the vet (before the buyer). Refusing is reject_cull, with a reason.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_ceo()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		if doc.custom_cull_flow not in culling.PROPOSED:
			frappe.throw(_("Only a sale or an insurance disposal needs the CEO's approval first."))
		culling.assert_at(doc, {culling.AWAITING_CEO}, "approved for culling")

		nxt = culling.after_ceo(doc)
		doc.db_set({
			"custom_review_status": nxt,
			"custom_ceo_approved_by": frappe.session.user,
			"custom_ceo_approved_on": now_datetime(),
			"custom_ceo_note": d.get("note") or None,
		}, update_modified=False)
		culling.set_cull_tag(doc.animal, True)
		return {"ok": True, "name": name, "status": nxt, "animal": doc.animal}

	return run(go, "livestock ceo_approve_cull failed")
