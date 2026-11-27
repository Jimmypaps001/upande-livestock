# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What the "Add insurance details" modal needs for one animal: choices and her current cover."""

import frappe

from upande_livestock.serverscripts.common import insurance_cover
from upande_livestock.serverscripts.common.envelope import as_dict, run


@frappe.whitelist()
def animal_cover_form(payload=None):
	def go():
		insurance_cover.guard_cover()
		d = as_dict(payload)
		animal = (d.get("animal") or "").strip()
		if not animal or not frappe.db.exists("Animal", animal):
			frappe.throw("Select an animal.")
		return {"ok": True, **insurance_cover.form_for(animal)}

	return run(go, "livestock animal_cover_form failed")
