# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock Accountant raises the insurance claim of a Claim case."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from upande_livestock.serverscripts.common import claims, culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run

#: Where the claim can be raised, and what raising it does to the case.
#:   Awaiting Claim / Death Confirmed -> Insurance Claimed   (Total Loss, sum insured)
#:   a salvage case once the CEO has approved the value (Awaiting Payment or later) keeps its
#:   status: the claim is an Impairment for sum insured minus the salvage sale.
SALVAGE_STATES = (culling.AWAITING_PAYMENT, culling.AWAITING_SIGNATURE, culling.POSTED)


@frappe.whitelist()
def raise_disposal_claim(payload):
	"""payload: case, incident_type (optional), documents (optional), notes (optional).

	The amount is worked out, never typed: SUM INSURED minus the salvage sale (nothing, when there
	was no salvage). Total Loss without salvage, Impairment with it (Upande Asset lets an
	Impairment claim sit beside a sale, and refuses a Total Loss on an Asset that is not scrapped).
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
		if doc.get("custom_insurance_claim"):
			frappe.throw(_("A claim ({0}) has already been raised for this case.").format(doc.custom_insurance_claim))
		salvage = bool(doc.get("custom_salvage"))
		status = doc.custom_review_status
		if salvage:
			if status not in SALVAGE_STATES or not doc.get("custom_value_approved_on"):
				frappe.throw(_("The claim waits for the CEO to approve the salvage value: it is the sum insured "
				               "minus that sale."))
		else:
			culling.assert_at(doc, {culling.AWAITING_CLAIM, culling.DEATH_CONFIRMED}, "claimed")

		docs = claims.documents(d.get("documents"))
		claims.check_private(docs)
		claim, missing = claims.raise_claim(doc, d.get("incident_type"), docs, d.get("notes"))
		changes = {"custom_insurance_claim": claim.name, "custom_claim_by": frappe.session.user,
		           "custom_claim_on": now_datetime()}
		if not salvage:
			changes["custom_review_status"] = culling.CLAIMED
		doc.db_set(changes, update_modified=False)
		return {"ok": True, "name": name, "status": changes.get("custom_review_status", status),
		        "claim": claim.name, "claim_status": claim.status, "treatment": claim.loss_treatment,
		        "amount_claimed": claim.amount_claimed, "missing_documents": missing}

	return run(go, "livestock raise_disposal_claim failed")
