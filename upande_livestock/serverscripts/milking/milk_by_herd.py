# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Milk yield over time, one series per herd, for the Milking dashboard chart."""

import frappe
from frappe.utils import add_days, date_diff, flt, getdate, today

from upande_livestock.serverscripts.common import colostrum
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run

MAX_DAYS = 400


def window(from_date, to_date):
	"""The (start, end) dates, defaulting to the last 30 days, never more than MAX_DAYS."""
	end = getdate(to_date) if to_date else getdate(today())
	start = getdate(from_date) if from_date else add_days(end, -29)
	if start > end:
		start, end = end, start
	if date_diff(end, start) >= MAX_DAYS:
		start = add_days(end, -(MAX_DAYS - 1))
	return start, end


def purpose_totals(rows):
	"""Kilograms by what the milk was for, over `rows`.

	`antibiotic_kg` is every kilogram poured away for antibiotic withdrawal,
	whether the whole milking was marked Antibiotic or part of a normal one was
	discarded for it. `other_discard_kg` is the rest of the discards."""
	out = {"normal_kg": 0.0, "colostrum_kg": 0.0, "antibiotic_kg": 0.0, "other_discard_kg": 0.0}
	for r in rows:
		purpose = colostrum.purpose_of(r.get("milk_purpose"))
		discarded = flt(r.get("discarded_kg"))
		out["normal_kg"] += flt(r.get("net_yield_kg")) if purpose == colostrum.NORMAL else 0
		out["colostrum_kg"] += flt(r.get("colostrum_kg"))
		if purpose == colostrum.ANTIBIOTIC or r.get("discard_reason") == "Antibiotic withdrawal":
			out["antibiotic_kg"] += discarded
		else:
			out["other_discard_kg"] += discarded
	return {k: round(v, 1) for k, v in out.items()}


ROW_FIELDS = [
	"herd", "recording_date", "milking_time", "net_yield_kg", "cows_milked",
	"milk_purpose", "colostrum_kg", "discarded_kg", "discard_reason",
]


def build(rows, start, end):
	"""Fold Milk Recording rows into per-herd daily series.

	Every day in the window is present for every herd that milked in it (0 when it
	did not), so the chart's lines share one x axis. Per-cow is the day's yield
	over the cows milked, the larger milking of the day (cows are milked more than
	once a day, so summing the cows would count each twice).
	"""
	days = [str(add_days(start, i)) for i in range(date_diff(end, start) + 1)]
	herds = {}
	for r in rows:
		# Colostrum and antibiotic milkings are not the saleable yield; they have
		# a net of 0 already, and their cow counts must not dilute the per-cow line.
		if colostrum.purpose_of(r.get("milk_purpose")) != colostrum.NORMAL:
			continue
		h = herds.setdefault(r["herd"], {})
		d = h.setdefault(str(r["recording_date"]), {"kg": 0.0, "cows": 0})
		d["kg"] += flt(r["net_yield_kg"])
		d["cows"] = max(d["cows"], int(r["cows_milked"] or 0))
	series = []
	for herd in sorted(herds):
		kg, per_cow = [], []
		for day in days:
			d = herds[herd].get(day)
			kg.append(round(d["kg"], 1) if d else 0)
			per_cow.append(round(d["kg"] / d["cows"], 2) if d and d["cows"] else None)
		series.append({"herd": herd, "kg": kg, "per_cow": per_cow, "total_kg": round(sum(kg), 1)})
	return {"days": days, "herds": series}


@frappe.whitelist()
def milk_by_herd(from_date=None, to_date=None):
	def go():
		guard_read("Milk Recording")
		start, end = window(from_date, to_date)
		rows = frappe.get_all(
			"Milk Recording",
			filters={"docstatus": 1, "recording_date": ["between", [start, end]]},
			fields=ROW_FIELDS,
			limit_page_length=0,
		)
		return {"ok": True, **build(rows, start, end), "purposes": purpose_totals(rows)}

	return run(go, "livestock milk_by_herd failed")
