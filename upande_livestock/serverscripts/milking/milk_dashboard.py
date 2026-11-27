"""The Milking dashboard's comparisons, in one call.

Three questions the single "net milk against date" line cannot answer:

* herds against each other, over time (the per-herd series),
* this period against the one before it, day for day,
* when in the day the cows give most (morning, afternoon, evening),

and, beside them, how much of the milk was NOT saleable: colostrum for the
calves and milk discarded under antibiotic withdrawal.

Everything is read in two queries (the period and the one before it) and folded
in Python, so the cost does not grow with the number of herds or sessions asked
about. Kilograms throughout, like the rest of the milk screens.
"""

import frappe
from frappe.utils import add_days, date_diff, flt, getdate

from upande_livestock.serverscripts.common import colostrum
from upande_livestock.serverscripts.common.envelope import guard_read, run
from upande_livestock.serverscripts.milking.milk_by_herd import ROW_FIELDS, build, purpose_totals, window

SESSIONS = (
	("morning", "Morning", "before 12:00"),
	("afternoon", "Afternoon", "12:00 to 16:59"),
	("evening", "Evening", "17:00 onwards"),
)


def _hour(value):
	"""Hour of a Time cell, which arrives as a timedelta, a time or a string."""
	if value is None or value == "":
		return None
	if hasattr(value, "total_seconds"):
		return int(value.total_seconds() // 3600) % 24
	if hasattr(value, "hour"):
		return value.hour
	try:
		return int(str(value).split(":")[0])
	except ValueError:
		return None


def session_of(milking_time):
	"""morning / afternoon / evening for a milking time (None when it has none)."""
	hour = _hour(milking_time)
	if hour is None:
		return None
	if hour < 12:
		return "morning"
	return "afternoon" if hour < 17 else "evening"


def session_split(rows, days):
	"""Saleable milk by session: per day, and averaged over the days that milked.

	`per_cow` is the mean of each day's session yield over the cows milked in it,
	so a session that milks fewer cows is not read as a worse one."""
	by_day = {d: {k: 0.0 for k, _l, _h in SESSIONS} for d in days}
	cows = {d: {k: 0 for k, _l, _h in SESSIONS} for d in days}
	for r in rows:
		if colostrum.purpose_of(r.get("milk_purpose")) != colostrum.NORMAL:
			continue
		key, day = session_of(r.get("milking_time")), str(r["recording_date"])
		if key is None or day not in by_day:
			continue
		by_day[day][key] += flt(r.get("net_yield_kg"))
		cows[day][key] += int(r.get("cows_milked") or 0)
	out = []
	grand = sum(sum(v.values()) for v in by_day.values())
	for key, label, hours in SESSIONS:
		milked = [d for d in days if by_day[d][key] > 0]
		total = sum(by_day[d][key] for d in days)
		per_cow = [by_day[d][key] / cows[d][key] for d in milked if cows[d][key]]
		out.append({
			"key": key, "label": label, "hours": hours,
			"total_kg": round(total, 1),
			"avg_kg": round(total / len(milked), 1) if milked else 0,
			"per_cow_kg": round(sum(per_cow) / len(per_cow), 2) if per_cow else None,
			"share_pct": round(100 * total / grand, 1) if grand else 0,
			"days": len(milked),
		})
	best = max((s for s in out if s["per_cow_kg"] is not None), key=lambda s: s["per_cow_kg"], default=None)
	return {
		"sessions": out,
		"by_day": [{"day": d, **{k: round(v, 1) for k, v in by_day[d].items()}} for d in days],
		"best": best["key"] if best else None,
	}


def day_totals(rows, days):
	totals = {d: 0.0 for d in days}
	for r in rows:
		day = str(r["recording_date"])
		if day in totals and colostrum.purpose_of(r.get("milk_purpose")) == colostrum.NORMAL:
			totals[day] += flt(r.get("net_yield_kg"))
	return [round(totals[d], 1) for d in days]


def compare(current_rows, previous_rows, days, previous_days):
	"""This period against the one before: daily totals aligned by position."""
	cur, prev = day_totals(current_rows, days), day_totals(previous_rows, previous_days)
	cur_sum, prev_sum = round(sum(cur), 1), round(sum(prev), 1)
	return {
		"previous_days": previous_days,
		"current_kg": cur,
		"previous_kg": prev,
		"current_total": cur_sum,
		"previous_total": prev_sum,
		"change_pct": round(100 * (cur_sum - prev_sum) / prev_sum, 1) if prev_sum else None,
	}


@frappe.whitelist()
def milk_dashboard(from_date=None, to_date=None):
	def go():
		guard_read("Milk Recording")
		start, end = window(from_date, to_date)
		length = date_diff(end, start) + 1
		prev_end = add_days(start, -1)
		prev_start = add_days(prev_end, -(length - 1))
		rows = frappe.get_all(
			"Milk Recording",
			filters={"docstatus": 1, "recording_date": ["between", [prev_start, end]]},
			fields=ROW_FIELDS,
			limit_page_length=0,
		)
		current = [r for r in rows if getdate(r["recording_date"]) >= start]
		previous = [r for r in rows if getdate(r["recording_date"]) < start]
		series = build(current, start, end)
		days = series["days"]
		previous_days = [str(add_days(prev_start, i)) for i in range(length)]
		return {
			"ok": True,
			**series,
			"comparison": {
				**compare(current, previous, days, previous_days),
				"previous_by_herd": {
					h["herd"]: h["total_kg"] for h in build(previous, prev_start, prev_end)["herds"]
				},
			},
			"session_split": session_split(current, days),
			"purposes": purpose_totals(current),
		}

	return run(go, "livestock milk_dashboard failed")
