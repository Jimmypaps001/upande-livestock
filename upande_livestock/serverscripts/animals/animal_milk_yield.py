# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""A cow's milk over time: derived today, actual when per-cow yields are recorded.

The farm records milk per herd per session, not per cow. Until it records per
cow, her day's milk is her herd's yield over the cows milked (Derived). Every
point says which it is (`source`), and `actual_yields` is the one place that
reads real per-cow figures: when a per-cow record exists for a day it replaces
the derived figure for that day, and the chart needs no change.

WHERE ACTUAL YIELDS WILL LIVE: a child table of Milk Recording, `Milk Recording
Animal` (animal, yield_kg), one row per cow per milking. `actual_yields` reads it
when the table exists and returns nothing until then.

Guards Milk Recording and Animal for reading.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt

from upande_livestock.serverscripts.common import animal_money as money
from upande_livestock.serverscripts.common import colostrum, herd_movement
from upande_livestock.serverscripts.common.envelope import run
from upande_livestock.serverscripts.milking.milk_by_herd import window

PER_COW_CHILD = "Milk Recording Animal"


def actual_yields(animal, start, end):
	"""{date: kg} the cow herself gave, from per-cow records; {} when there are none."""
	if not frappe.db.table_exists(PER_COW_CHILD):
		return {}
	rows = frappe.db.sql(
		f"""SELECT m.recording_date, SUM(c.yield_kg)
		    FROM `tab{PER_COW_CHILD}` c JOIN `tabMilk Recording` m ON m.name = c.parent
		    WHERE c.animal = %s AND m.docstatus = 1 AND m.recording_date BETWEEN %s AND %s
		    GROUP BY m.recording_date""",
		(animal, start, end),
	)
	return {str(d): flt(kg) for d, kg in rows}


def derived_yields(herd, recordings):
	"""{date: kg} per cow from the herd's Normal recordings: yield over cows milked."""
	out = {}
	for r in recordings:
		cows = int(r.get("cows_milked") or 0)
		if cows <= 0 or colostrum.purpose_of(r.get("milk_purpose")) != colostrum.NORMAL:
			continue
		day = str(r["recording_date"])
		out[day] = out.get(day, 0.0) + flt(r.get("total_yield_kg")) / cows
	return out


def merge(days, derived, actual):
	"""One point per day that has either; an actual figure replaces the derived one."""
	points = []
	for day in days:
		if day in actual:
			points.append({"date": day, "kg": round(actual[day], 2), "source": "actual"})
		elif day in derived:
			points.append({"date": day, "kg": round(derived[day], 2), "source": "derived"})
	return points


@frappe.whitelist()
def animal_milk_yield(animal=None, from_date=None, to_date=None):
	def go():
		money.guard_finances("Milk Recording")
		if not animal:
			frappe.throw(_("Which animal?"))
		row = frappe.db.get_value("Animal", animal, ["current_herd", "sex"], as_dict=True)
		if not row:
			frappe.throw(_("{0} is not an animal.").format(animal))
		start, end = window(from_date, to_date)
		days = [str(add_days(start, i)) for i in range(date_diff(end, start) + 1)]
		herd = row.current_herd
		milked = row.sex == "Female" and herd in herd_movement.milking_herds()
		recordings = []
		if milked:
			recordings = frappe.get_all(
				"Milk Recording",
				filters={"herd": herd, "docstatus": 1, "recording_date": ["between", [start, end]]},
				fields=["recording_date", "total_yield_kg", "cows_milked", "milk_purpose"],
				limit_page_length=0,
			)
		actual = actual_yields(animal, start, end)
		points = merge(days, derived_yields(herd, recordings), actual)
		return {
			"ok": True, "animal": animal, "herd": herd, "from_date": str(start), "to_date": str(end),
			"milked": bool(milked or actual), "points": points,
			"derived_only": not actual,
		}

	return run(go, "livestock animal_milk_yield failed")
