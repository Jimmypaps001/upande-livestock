# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Route B: she died, and is sold for salvage."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from upande_livestock.serverscripts.common import culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run


@frappe.whitelist()
def start_salvage(payload):
	"""payload: case. Opens the sale steps for a Death Confirmed case.

	From here it is agent-three's sale route unchanged: the manager agrees the buyer and a draft
	invoice is made (approve_cull), the CEO approves the value, Accounts submits and is paid, the
	manager signs the delivery note (the disposal form), the CEO signs and she leaves. The claim,
	an Impairment for sum insured minus the salvage sale, is raised by the Livestock Accountant once
	the CEO has approved the value (raise_disposal_claim). Salvaging is the manager's act, as the
	buyer is.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_manager()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		if doc.custom_cull_flow != culling.CLAIM:
			frappe.throw(_("{0} is not an insurance case.").format(name))
		culling.assert_at(doc, {culling.DEATH_CONFIRMED}, "salvaged (the insurer must confirm the death first)")
		nxt = culling.CLAIM_BRANCHES[culling.DEATH_CONFIRMED]["start_salvage"]
		doc.db_set({"custom_review_status": nxt, "custom_salvage": 1, "custom_salvage_by": frappe.session.user,
		            "custom_salvage_on": now_datetime()}, update_modified=False)
		return {"ok": True, "name": name, "status": nxt}

	return run(go, "livestock start_salvage failed")
