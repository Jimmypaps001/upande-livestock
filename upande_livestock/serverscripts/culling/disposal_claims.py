# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Every insurance claim raised through the culling flow, and where it stands."""

import frappe
from frappe.utils import flt

from upande_livestock.serverscripts.common import claims, culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run


@frappe.whitelist()
def disposal_claims(payload=None):
	"""payload: status (optional, a claim status). The claims list of the Claims route: ONE place.

	Everyone who reads Livestock Disposal reads it; only the Livestock Accountant acts on it (the
	page shows the buttons by the `cull_claim` capability, the endpoints refuse anyone else).
	"""

	def go():
		guard_read("Livestock Disposal")
		d = as_dict(payload)
		rows = frappe.db.sql(
			"""SELECT d.name AS `case`, d.animal, d.animal_name, d.disposal_date, d.custom_review_status AS status,
			          d.custom_salvage AS salvage, d.custom_sum_insured AS sum_insured, d.docstatus,
			          d.custom_insurance_claim AS claim,
			          c.status AS claim_status, c.loss_treatment, c.amount_claimed, c.amount_approved,
			          c.amount_received, c.outstanding_amount
			   FROM `tabLivestock Disposal` d
			   JOIN `tabInsurance Claim` c ON c.name = d.custom_insurance_claim
			   WHERE d.docstatus < 2 AND d.custom_cull_flow = %(flow)s
			   ORDER BY d.modified DESC LIMIT 500""",
			{"flow": culling.CLAIM}, as_dict=True)
		out = []
		for r in rows:
			if d.get("status") and r["claim_status"] != d["status"]:
				continue
			r["disposal_date"] = str(r["disposal_date"])
			r["salvage"] = bool(r["salvage"])
			for k in ("sum_insured", "amount_claimed", "amount_approved", "amount_received", "outstanding_amount"):
				r[k] = flt(r[k])
			r["missing_documents"] = claims.missing_documents(r["claim"])
			out.append(r)
		return {"ok": True, "claims": out, "incident_types": claims.incident_types(),
		        "default_incident_type": claims.default_incident_type()}

	return run(go, "livestock disposal_claims failed")
