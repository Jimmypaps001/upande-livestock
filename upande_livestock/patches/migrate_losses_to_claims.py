# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Last week's Livestock Loss records become cases of the ONE claims flow.

A loss that raised an insurance claim now lives on the Culling board as a Claim case, linked to the
same Upande Asset Insurance Claim; its disposal (if one was made) carries the claim. Nothing is
deleted: the loss records stay as read-only history, marked Closed with a comment that names the case.

  * disposal posted      -> the disposal is a Claim case, Posted, carrying the claim.
  * disposal still draft -> a Claim case where the claim stands (a sale that was waiting becomes a
                            disposal: the buyer and price are kept in its reason).
  * no disposal, animal still here, a claim exists -> a new Claim case at the claim's step.
  * a loss with no claim and no disposal: nothing to carry over.

Idempotent: a loss already carried over (comment) or whose claim a case already holds is skipped.
"""

import frappe
from frappe.utils import flt

from upande_livestock.serverscripts.common import claims, culling

DONE = "Moved to the claims flow"


def _case_status(claim_name, animal_gone):
	if not claim_name or not frappe.db.exists("Insurance Claim", claim_name):
		return culling.AWAITING_CLAIM
	docstatus, status = frappe.db.get_value("Insurance Claim", claim_name, ["docstatus", "status"])
	if status == "Rejected":
		return culling.REJECTED
	if status == "Cancelled":
		return culling.AWAITING_CLAIM
	if docstatus == 1 and status in claims.DECIDED:
		return culling.POSTED if animal_gone else culling.AWAITING_SIGNATURE
	return culling.CLAIMED


def _carry_over(loss):
	claim = loss.claim if loss.claim and frappe.db.exists("Insurance Claim", loss.claim) else None
	if claim and frappe.db.exists("Livestock Disposal", {"custom_insurance_claim": claim}):
		return None
	disposal = loss.disposal if loss.disposal and frappe.db.exists("Livestock Disposal", loss.disposal) else None
	if disposal and frappe.db.get_value("Livestock Disposal", disposal, "docstatus") == 2:
		disposal = None
	gone = bool(frappe.db.get_value("Animal", loss.animal, "disabled"))
	note = "Moved from loss {0}.".format(loss.name)
	case = None
	if disposal:
		d = frappe.get_doc("Livestock Disposal", disposal)
		if d.get("custom_cull_flow") and d.custom_cull_flow != culling.CLAIM:
			return None  # a normal cull case that merely shares the animal; do not turn it into a claim
		updates = {"custom_cull_flow": culling.CLAIM, "custom_sum_insured": claims.sum_insured(d.animal, d.disposal_date)}
		if claim:
			updates["custom_insurance_claim"] = claim
		if d.docstatus == 1:
			updates["custom_review_status"] = culling.POSTED
		else:
			updates["custom_review_status"] = _case_status(claim, gone)
			if d.disposal_type == "Sold":
				updates["disposal_type"] = "Condemned"
				updates["reason_details"] = "\n".join(x for x in (
					d.reason_details, note, "Was a sale to {0} at {1}.".format(
						d.buyer_name or d.customer or "a buyer", d.sale_price)) if x)
		d.db_set(updates, update_modified=False)
		case = d.name
	elif claim and not gone:
		d = frappe.new_doc("Livestock Disposal")
		d.update({
			"animal": loss.animal, "disposal_date": loss.incident_date, "disposal_type": "Condemned",
			"custom_cull_flow": culling.CLAIM, "custom_review_status": _case_status(claim, gone),
			"custom_insurance_claim": claim, "custom_evidence": note, "reason_details": loss.notes or note,
			"custom_sum_insured": claims.sum_insured(loss.animal, loss.incident_date),
		})
		d.flags.ignore_permissions = True
		d.flags.ignore_mandatory = True
		d.insert()
		case = d.name
	if not case:
		return None
	frappe.db.set_value("Livestock Loss", loss.name, "status", "Closed", update_modified=False)
	frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Livestock Loss",
	                "reference_name": loss.name, "content": "{0}: {1}.".format(DONE, case)}).insert(ignore_permissions=True)
	return case


def execute():
	if not frappe.db.table_exists("Livestock Loss"):
		return
	for loss in frappe.get_all("Livestock Loss", fields=["name", "animal", "claim", "disposal", "incident_date", "notes"],
	                           order_by="creation"):
		if frappe.db.exists("Comment", {"reference_doctype": "Livestock Loss", "reference_name": loss.name,
		                                "content": ["like", DONE + "%"]}):
			continue
		_carry_over(loss)
