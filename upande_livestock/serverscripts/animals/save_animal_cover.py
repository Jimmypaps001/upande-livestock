# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Enter or change an animal's (or several animals') insurance cover in Upande Asset."""

import frappe

from upande_livestock.serverscripts.common import insurance_cover
from upande_livestock.serverscripts.common.envelope import as_dict, run


@frappe.whitelist()
def save_animal_cover(payload):
	"""New policy over `animals`, or (with `policy` + one `animal`) a change to its details."""

	def go():
		insurance_cover.guard_cover()
		insurance_cover.guard_cover()
		d = as_dict(payload)
		file = d.get("file")
		if d.get("policy"):
			res = insurance_cover.update_cover(d["policy"], d.get("animal"), d, file)
		else:
			animals = d.get("animals") or ([d["animal"]] if d.get("animal") else [])
			res = insurance_cover.create_cover(animals, d, file)
		return {"ok": True, **res}

	return run(go, "livestock save_animal_cover failed")
