# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""expand_concentrates: split out of feeding.expand_concentrate (one endpoint per file); that module still
re-exports it, so the old dotted path resolves."""

import frappe
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run


@frappe.whitelist()
def expand_concentrates(payload=None, lines=None):

	# Shared helpers live with the module this was split from; imported at call time because that module re-exports this one.
	from upande_livestock.serverscripts.feeding.expand_concentrate import expand_lines
	def go():
		guard_read("BOM")
		body = as_dict(payload)
		raw = lines if lines is not None else body.get("lines") or []
		if isinstance(raw, str):
			raw = frappe.parse_json(raw)
		out, expanded = expand_lines(raw)
		names = {i: frappe.db.get_value("Item", i, "item_name") or i for i in [r["item_code"] for r in out]}
		for r in out:
			r["item_name"] = names[r["item_code"]]
		return {"ok": True, "lines": out, "expanded": expanded}

	return run(go, "livestock expand_concentrates failed")
