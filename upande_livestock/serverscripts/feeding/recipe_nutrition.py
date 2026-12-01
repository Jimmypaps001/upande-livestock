# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""recipe_nutrition: split out of feeding.feed_nutrition (one endpoint per file); that module still
re-exports it, so the old dotted path resolves."""

import frappe
from frappe.utils import flt
from upande_livestock.serverscripts.common.envelope import guard_read, run


@frappe.whitelist()
def recipe_nutrition(bom):
	"""The figures of an existing BOM, per its own output (its lines, as written)."""

	# Shared helpers live with the module this was split from; imported at call time because that module re-exports this one.
	from upande_livestock.serverscripts.feeding.feed_nutrition import nutrition_of

	def go():
		guard_read("BOM")
		guard_read("Livestock Feed")
		if not frappe.db.exists("BOM", bom):
			frappe.throw(frappe._("{0} is not a BOM.").format(bom))
		rows = frappe.get_all(
			"BOM Item", filters={"parent": bom, "parenttype": "BOM"},
			fields=["item_code", "qty", "uom"], order_by="idx asc",
		)
		res = nutrition_of([(r.item_code, flt(r.qty), r.uom) for r in rows])
		res["ok"] = True
		res["bom"] = bom
		return res

	return run(go, "livestock recipe_nutrition failed")
