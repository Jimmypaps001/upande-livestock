# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The approval and signing trail of an animal's culling cases."""

import frappe

from upande_livestock.serverscripts.common import cull_trail as trail_of
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run


@frappe.whitelist()
def cull_trail(payload=None):
	"""payload: animal. Every case ever raised for her with who approved or signed it and when."""

	def go():
		guard_read("Livestock Disposal")
		animal = (as_dict(payload).get("animal") or "").strip()
		cases = frappe.get_all("Livestock Disposal", filters={"animal": animal, "docstatus": ["<", 2]},
		                       pluck="name", order_by="creation desc")
		return {"ok": True, "animal": animal,
		        "approved_for_culling": bool(frappe.db.get_value("Animal", animal, "custom_approved_for_culling")),
		        "cases": [trail_of.summary(frappe.get_doc("Livestock Disposal", c)) for c in cases]}

	return run(go, "livestock cull_trail failed")
