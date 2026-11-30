# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The book number to offer a newborn calf, and whether a typed one is free."""

import frappe

from upande_livestock.serverscripts.common import animal_id
from upande_livestock.serverscripts.common.envelope import guard_read, run


@frappe.whitelist()
def suggest_book_number(sex=None, birth_date=None, count=1, check=None):
	"""A for a heifer, B for a bull, then sequence/year: A063/26, B038/26.

	`count` asks for consecutive numbers (twins). `check` is a number somebody
	typed; the answer says whether it would be accepted and, if not, why - which
	names the animal that already holds it. Used by the desk and the phone.
	"""

	def go():
		guard_read("Animal")
		ids = animal_id.suggest(sex, birth_date, count)
		out = {
			"ok": True,
			"id": ids[0] if ids else "",
			"ids": ids,
			"prefix": animal_id.prefix_for_sex(sex),
			"year": 2000 + animal_id.year_of(birth_date),
		}
		if check:
			try:
				out["check"] = {"ok": True, "id": animal_id.validate_typed(check, sex, birth_date)}
			except frappe.ValidationError as e:
				out["check"] = {"ok": False, "error": frappe.safe_decode(str(e))}
				frappe.clear_messages()
		return out

	return run(go, "livestock suggest_book_number failed")
