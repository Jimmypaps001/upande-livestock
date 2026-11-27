# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What waits on the Livestock CEO: the Approvals page."""

import frappe

from upande_livestock.serverscripts.common import cull_trail, culling, disposal_form
from upande_livestock.serverscripts.common.envelope import guard_read, run

WAITING = (culling.AWAITING_CEO, culling.AWAITING_VALUE, culling.AWAITING_SIGNATURE)
ACTION = {
	culling.AWAITING_CEO: "approve_cull",
	culling.AWAITING_VALUE: "approve_value",
	culling.AWAITING_SIGNATURE: "sign_form",
}


@frappe.whitelist()
def ceo_approvals(payload=None):
	"""Animals proposed for culling, in the three places the CEO acts, each with her key stats.

	`stats` carries photo, age, lactation, yield, repro status, health, and
	`stats.finance` the daily cost against daily output with its breakdown.
	"""

	def go():
		guard_read("Livestock Disposal")
		rows = frappe.get_all(
			"Livestock Disposal", filters={"docstatus": 0, "custom_review_status": ["in", WAITING]},
			pluck="name", order_by="modified asc")
		items = []
		for name in rows:
			doc = frappe.get_doc("Livestock Disposal", name)
			item = cull_trail.summary(doc)
			item.update({
				"action": ACTION[doc.custom_review_status], "animal_name": doc.animal_name,
				"reason": doc.reason_details or doc.get("custom_evidence"), "evidence": doc.get("custom_evidence"),
				"buyer_name": doc.buyer_name, "sale_price": doc.sale_price, "flow": doc.custom_cull_flow,
				"has_delivery_note": bool(doc.get("custom_delivery_note")),
				"stats": disposal_form.key_stats(doc.animal),
			})
			items.append(item)
		return {"ok": True, "items": items,
		        "counts": {a: sum(1 for i in items if i["action"] == a) for a in ACTION.values()}}

	return run(go, "livestock ceo_approvals failed")
