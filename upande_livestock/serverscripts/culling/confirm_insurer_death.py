# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Route B: the insurer confirms the animal died."""

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime, today

from upande_livestock.serverscripts.common import culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run
from upande_livestock.serverscripts.culling.record_mortality import CAUSES


@frappe.whitelist()
def confirm_insurer_death(payload):
	"""payload: case, death_cause (from record_mortality's list), death_date (optional), remarks.

	Records the death ON THE CASE with the same fixed list of causes record_mortality uses. It does
	not run record_mortality itself: that posts a separate Died disposal and scraps the Asset at
	once, and a salvage sale needs the Asset still on the books (a scrapped Asset cannot be sold).
	The animal leaves, as Culled, when the CEO signs; the Asset is scrapped by the claim (no
	salvage) or sold by the salvage invoice. After this the case offers Salvage or Claim.
	"""

	def go():
		guard_read("Livestock Disposal")
		if not (culling._has(culling.CLAIM_ROLE) or culling._has(culling.MANAGER_ROLE)):
			frappe.throw(_("Only the {0} or a {1} can record that the insurer confirmed the death.").format(
				culling.CLAIM_ROLE, culling.MANAGER_ROLE), frappe.PermissionError)
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		cause = (d.get("death_cause") or "").strip()
		if cause not in CAUSES:
			frappe.throw(_("Choose a cause of death from the list. Detail goes in the remarks."))
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		if doc.custom_cull_flow != culling.CLAIM:
			frappe.throw(_("{0} is not an insurance case.").format(name))
		culling.assert_at(doc, {culling.AWAITING_CLAIM}, "marked as dead (the insurer's confirmation comes before a claim is raised)")
		when = getdate(d.get("death_date") or today())
		if when > getdate(today()):
			frappe.throw(_("The death date cannot be in the future."))
		nxt = culling.CLAIM_BRANCHES[culling.AWAITING_CLAIM]["confirm_insurer_death"]
		remarks = "\n".join(x for x in (doc.reason_details, d.get("remarks")) if x) or None
		doc.db_set({
			"custom_review_status": nxt, "custom_death_cause": cause, "disposal_date": when,
			"reason_details": remarks, "custom_death_confirmed_by": frappe.session.user,
			"custom_death_confirmed_on": now_datetime(),
		}, update_modified=False)
		return {"ok": True, "name": name, "status": nxt, "death_cause": cause}

	return run(go, "livestock confirm_insurer_death failed")
