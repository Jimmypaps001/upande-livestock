# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock Accountant records the insurer's decision on a claim."""

import frappe
from frappe import _

from upande_livestock.serverscripts.common import claims, culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run


@frappe.whitelist()
def settle_disposal_claim(payload):
	"""payload: case, decision ("Approved" or "Rejected"), amount_approved (optional), reason (a rejection's).

	Approved: for a Total Loss her Asset is scrapped first (Upande Asset will not approve it
	otherwise), the claim is approved through Upande Asset's own workflow, and the case moves to the
	CEO's signature (the claim's own event does the move, so approving it in Upande Asset does the
	same). Rejected: the case closes with the insurer's reason. Money arriving is Accounts' Payment
	Entry in Upande Asset; this records the decision, not the receipt.
	"""

	def go():
		guard_read("Livestock Disposal")
		culling.assert_claimer()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		if doc.custom_cull_flow != culling.CLAIM:
			frappe.throw(_("{0} is not an insurance case.").format(name))
		if not doc.get("custom_insurance_claim"):
			frappe.throw(_("Raise the insurance claim first."))
		if not doc.get("custom_salvage"):
			culling.assert_at(doc, {culling.CLAIMED}, "settled")
		# (A salvage case's claim is settled whenever the insurer answers, even after she has left.)
		claim = claims.decide(doc, d.get("decision"), d.get("amount_approved"), d.get("reason"))
		doc.reload()
		claims.sync_case(claim)  # idempotent: the claim's own event already moved a CLAIMED case
		doc.reload()
		return {"ok": True, "name": name, "status": doc.custom_review_status, "claim": claim.name,
		        "claim_status": claim.status, "amount_approved": claim.amount_approved}

	return run(go, "livestock settle_disposal_claim failed")
