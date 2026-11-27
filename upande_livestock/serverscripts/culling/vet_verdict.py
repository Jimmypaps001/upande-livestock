# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The veterinary half of a cull decision."""

import frappe
from frappe import _
from frappe.utils import today

from upande_livestock.serverscripts.common import culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run
from upande_livestock.serverscripts.common.vet import resolve_vet

VERDICTS = ("Fit for sale", "Not fit for sale", "Recommends disposal")


@frappe.whitelist()
def vet_verdict(payload):
	"""Record what the vet found, and move the case where that verdict sends it.

	A VERDICT OF "NOT FIT FOR SALE" ENDS THE CASE. The manager does not get to
	approve past it — that is the whole point of asking a vet before a buyer is
	involved, and an approval that could overrule the health finding would make
	the gate decorative.

	A disposal is the vet's own call, so a recommendation to dispose needs
	nobody else's signature; a sale still has to clear the manager afterwards.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_vet()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		verdict = (d.get("verdict") or "").strip()
		if verdict not in VERDICTS:
			frappe.throw(_("The verdict is one of: {0}.").format(", ".join(VERDICTS)))
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))

		doc = frappe.get_doc("Livestock Disposal", name)
		culling.assert_at(doc, {culling.AWAITING_VET}, "seen by a vet")
		if doc.custom_cull_flow == culling.CLAIM and verdict != "Recommends disposal":
			frappe.throw(_("For an insured animal the vet recommends disposal; there is no sale to be fit for."))
		if doc.custom_cull_flow in culling.PROPOSED and not doc.get("custom_ceo_approved_on"):
			frappe.throw(_("The Livestock CEO has not approved this animal for culling yet, so the "
			               "vet is not asked."))

		vet = resolve_vet(d)
		notes = d.get("notes") or None
		if not vet:
			notes = "\n".join(x for x in (notes, _("Seen by: {0}").format(frappe.session.user)) if x)

		nxt = culling.next_after_vet(doc.custom_cull_flow, verdict)
		doc.db_set({
			"custom_vet_verdict": verdict,
			"custom_vet_notes": notes,
			# The vet's record when this user is one; a vet role with no record
			# yet is named in the notes so the verdict still says who gave it.
			"vet": vet,
			"custom_vet_on": today(),
			"custom_review_status": nxt,
			"custom_rejected_reason": (
				_("The vet found her not fit for sale.") if nxt == culling.REJECTED else None
			),
		}, update_modified=False)
		if nxt == culling.REJECTED:
			culling.set_cull_tag(doc.animal, False)

		return {"ok": True, "name": name, "verdict": verdict, "status": nxt}

	return run(go, "livestock vet_verdict failed")
