"""What the milking screen offers: the herds that can be milked, and who is recording.

Read-guarded on Milk Recording — the doctype the screen exists to create."""

import frappe

from upande_livestock.serverscripts.common.choices import RETIRED_STATUSES, animal_label
from upande_livestock.serverscripts.common.company import default_company
from upande_livestock.serverscripts.common.employee import current_employee
from upande_livestock.serverscripts.common.envelope import guard_read, run
from upande_livestock.serverscripts.common import herd_movement


@frappe.whitelist()
def milking_options():
	"""Herds that are actually in milk.

	Offering every herd let a milking be recorded against calves and dry cows.
	The lactation groups are read off Herd Movement settings rather than marked
	by hand, because a hand-marked list drifts the first time a herd is renamed
	or added.
	"""

	def go():
		guard_read("Milk Recording")

		allowed = herd_movement.milking_herds()
		filters = {"name": ["in", allowed]} if allowed else None
		herds = frappe.get_all(
			"Herds", filters=filters, fields=["name", "herd_name", "cost_center"],
			order_by="herd_name asc",
		)
		cows = frappe.get_all(
			"Animal",
			filters={"current_herd": ["in", [h.name for h in herds]], "disabled": 0, "sex": "Female",
			         "status": ["not in", RETIRED_STATUSES]},
			fields=["name", "tag_number", "burn_name", "current_herd"],
			order_by="tag_number asc", limit_page_length=3000,
		) if herds else []
		return {
			"ok": True,
			"cows": [
				{"id": c.name, "label": animal_label(c), "name": c.burn_name or "", "herd": c.current_herd}
				for c in cows
			],
			"herds": [{"name": h.name, "label": h.herd_name or h.name} for h in herds],
			"restricted_to": allowed,
			"company": default_company(),
			"employee": current_employee(),
		}

	return run(go, "livestock milking_options failed")
