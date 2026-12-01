# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Which animals the figures argue against keeping, and the figures themselves.

Two sets of measures, each shown only where there are records for it: the
breeding and health record of a cow (Kaitet), and average daily gain against
the herd's target (Mutara). A dairy cow with no weighings is judged on her
breeding; a steer with no calvings on his gain."""

import frappe
from frappe.utils import add_days, date_diff, flt, getdate, today

from upande_livestock.serverscripts.common.animal import RETIRED_STATUSES
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run
from upande_livestock.serverscripts.common.gain import adg_between, herd_target_adg, weights_for_many
from upande_livestock.serverscripts.common.gain import period_days as _period

#: How far back the yearly bars go. Five is a cow's working life on this farm;
#: further back is a different animal in the same skin.
YEARS = 5

#: What counts as a long time to be open. 120 days past calving with nothing
#: holding is roughly one lost lactation a year, which is the number a manager
#: actually feels.
OPEN_DAYS_CONCERN = 120

#: Served this many times since she last held, and she is being paid for
#: without answering.
REPEAT_SERVICES = 3

#: Days ill in the last year before it is worth saying out loud.
SICK_DAYS_CONCERN = 21

#: Most a shortfall in gain can weigh. A shortfall of the whole target (no gain
#: at all) weighs this much; a smaller one weighs in proportion, never below
#: the floor, so any animal under target is visibly on the list.
GAIN_WEIGHT_MAX = 50
GAIN_WEIGHT_MIN = 10


@frappe.whitelist()
def cull_candidates(payload=None):
	"""Rank the herd by the case against each cow, worst first.

	A SUGGESTION, NEVER A DECISION. Everything here is read off records that
	already exist — services that did not hold, pregnancies lost, days under
	treatment, the interval between her calvings. No cow is culled by arithmetic
	and none is protected by it either: the list exists so the four or five
	worth looking at are not buried under four hundred that are fine, and the
	screen lets a manager raise a case against any animal at all.

	WHY EACH ONE IS HERE IS THE POINT. A ranked list with no reasons is an
	oracle, and nobody signs a disposal on an oracle's say-so. Every candidate
	carries the reasons that put her there, her own figures beside the herd's,
	and her last five years, so the argument can be read rather than trusted.

	PER-ANIMAL MILK IS NOT RECORDED ON THIS FARM — Milk Recording is per herd
	per session — so "low produce" cannot mean litres. It means what the records
	can actually support: the milk a health case cost her where somebody wrote
	it down, and the interval between her calvings, which is the farm's real
	measure of how much lactation it got out of her.

	Where an animal is weighed (beef), its average daily gain over the period
	(90 days by default) is measured against its herd's target too.
	"""

	def go():
		guard_read("Animal")
		d = as_dict(payload) if payload else {}
		want = int(d.get("limit") or 25)
		days = _period(d.get("period_days"))

		# Every sex: a cow is judged on her breeding, and any weighed animal —
		# a steer as much as a heifer — on its gain.
		animals = frappe.get_all(
			"Animal",
			filters=[
				["status", "not in", list(RETIRED_STATUSES)],
				["disabled", "=", 0],
			],
			fields=["name", "burn_name", "tag_number", "current_herd", "date_of_birth",
			        "status", "last_calving_date", "repro_status"],
			limit_page_length=0,
		)
		if not animals:
			return {"ok": True, "candidates": [], "considered": 0, "herd": {}, "period_days": days}

		facts = _facts([a.name for a in animals], days)
		targets = {h: herd_target_adg(h) for h in {a.current_herd for a in animals}}
		herd = _medians(animals, facts)

		out = []
		for a in animals:
			f = facts.get(a.name, _blank())
			open_days = _open_days(a, f)
			target = targets.get(a.current_herd)
			reasons = _reasons(a, f, open_days, target, days)
			if not reasons:
				continue
			out.append({
				"animal": a.name,
				"name": a.tag_number or a.burn_name or a.name,
				"herd": a.current_herd,
				"status": a.status,
				"age_days": date_diff(today(), getdate(a.date_of_birth)) if a.date_of_birth else None,
				"period_adg": _round(f["period_adg"]),
				"target_adg": _round(target),
				"score": sum(r["weight"] for r in reasons),
				"reasons": reasons,
				"bars": _bars(f, herd, open_days, target),
				"years": _years(f),
			})

		out.sort(key=lambda r: (-r["score"], r["name"]))
		return {
			"ok": True,
			"candidates": out[:want],
			"considered": len(animals),
			"flagged_count": len(out),
			"herd": herd,
			"period_days": days,
			# Said in the payload so the screen does not have to know the farm's
			# recording habits to caption its own chart honestly.
			"per_animal_milk": False,
		}

	return run(go, "livestock cull_candidates failed")


def _round(value, places=3):
	return None if value is None else round(flt(value), places)


def _blank():
	return {
		"period_adg": None,
		"calvings": [], "abortions": [], "services": [], "conceptions": [],
		"sick_days": 0.0, "sick_days_year": 0.0, "sick_by_year": {}, "cases": 0, "lost_kg": 0.0,
		"last_conception": None,
	}


def _facts(names, period_days=None):
	"""Everything the ranking needs, in four passes over the whole herd.

	Per animal it would be four hundred round trips for a page nobody waits
	for, so the queries are grouped and the arithmetic is done here.
	"""
	facts = {n: _blank() for n in names}
	year_ago = add_days(today(), -365)
	start = add_days(today(), -_period(period_days))

	for name, points in weights_for_many(names, birth=False).items():
		facts[name]["period_adg"] = adg_between(points, start, today())

	for row in frappe.db.sql(
		"""SELECT animal, event_type, event_date, pregnancy_confirmation_status
		   FROM `tabLivestock Event`
		   WHERE docstatus = 1
		     AND event_type IN ('Calving', 'Abortion', 'Service')
		     AND event_date IS NOT NULL""",
		as_dict=True,
	):
		f = facts.get(row.animal)
		if not f:
			continue
		on = getdate(row.event_date)
		if row.event_type == "Calving":
			f["calvings"].append(on)
		elif row.event_type == "Abortion":
			f["abortions"].append(on)
		else:
			f["services"].append(on)
			if (row.pregnancy_confirmation_status or "") == "Confirmed":
				f["conceptions"].append(on)

	for row in frappe.db.sql(
		"""SELECT animal, opened_date, closed_date, case_status,
		          duration_days, production_loss_kg
		   FROM `tabLivestock Health Case`
		   WHERE docstatus = 1 AND opened_date IS NOT NULL""",
		as_dict=True,
	):
		f = facts.get(row.animal)
		if not f:
			continue
		opened = getdate(row.opened_date)
		# An open case is still costing days. Taking duration_days at face value
		# would report a cow who has been under treatment for six weeks as
		# having been ill for none, because nobody closes a case that is not
		# over.
		if row.duration_days:
			days = flt(row.duration_days)
		elif row.closed_date:
			days = date_diff(getdate(row.closed_date), opened)
		else:
			days = date_diff(today(), opened)
		days = max(days, 0.0)
		f["cases"] += 1
		f["sick_days"] += days
		f["sick_by_year"][opened.year] = f["sick_by_year"].get(opened.year, 0.0) + days
		if opened >= getdate(year_ago):
			f["sick_days_year"] += days
		f["lost_kg"] += flt(row.production_loss_kg)

	for f in facts.values():
		f["calvings"].sort()
		f["abortions"].sort()
		f["services"].sort()
		f["conceptions"].sort()
		f["last_conception"] = f["conceptions"][-1] if f["conceptions"] else None

	return facts


def _interval(calvings):
	"""Her average calving interval in days, or None if she has calved once."""
	if len(calvings) < 2:
		return None
	# A zero or negative gap is two calvings entered on one day by the register
	# load, not a cow who calved twice in a morning. Counting them would drag
	# the herd median to nothing and make every real interval look terrible.
	gaps = [date_diff(b, a) for a, b in zip(calvings, calvings[1:]) if date_diff(b, a) > 0]
	if not gaps:
		return None
	return round(sum(gaps) / len(gaps))


def _open_days(animal, facts):
	"""Days since she last calved with nothing holding since."""
	last = facts["calvings"][-1] if facts["calvings"] else None
	if not last:
		return None
	if (animal.repro_status or "").strip().lower() in ("pregnant", "confirmed", "in calf"):
		return None
	if facts["last_conception"] and facts["last_conception"] > last:
		return None
	return date_diff(today(), last)


def _services_since(facts):
	"""Services since she last held — the ones the farm paid for and got nothing."""
	# The LATER of the two. A cow who conceived and then calved has answered
	# for every service up to the calving; counting from the conception would
	# hold three-year-old failures against her forever.
	marks = [d for d in (facts["last_conception"],
	                     facts["calvings"][-1] if facts["calvings"] else None) if d]
	since = max(marks) if marks else None
	if since:
		return sum(1 for s in facts["services"] if s > since)
	return len(facts["services"])


def _median(values):
	rows = sorted(v for v in values if v is not None)
	if not rows:
		return None
	mid = len(rows) // 2
	return rows[mid] if len(rows) % 2 else (rows[mid - 1] + rows[mid]) / 2.0


def _medians(animals, facts):
	"""The herd she is being measured against, over the cows that have each measure.

	Median, not mean: one nine-calving matriarch drags a mean far enough that
	half the herd reads as below it, which is precisely the comparison this
	exists to make honest.
	"""
	intervals, opens, sick, gains = [], [], [], []
	for a in animals:
		f = facts.get(a.name, _blank())
		intervals.append(_interval(f["calvings"]))
		opens.append(_open_days(a, f))
		sick.append(f["sick_days_year"])
		gains.append(f["period_adg"])
	return {
		"calving_interval": _median(intervals),
		"open_days": _median(opens),
		"sick_days": _median(sick),
		"period_adg": _round(_median(gains)),
	}


def _reasons(animal, facts, open_days, target=None, period_days=None):
	"""The case against her, in as many sentences as there are facts for.

	Each carries its own weight so the ranking can be read off the reasons
	rather than off a number nobody can take apart.
	"""
	out = []
	interval = _interval(facts["calvings"])
	repeats = _services_since(facts)
	losses = len(facts["abortions"])
	adg = facts["period_adg"]

	if adg is not None and target and adg < target:
		shortfall = (target - adg) / target
		weight = max(GAIN_WEIGHT_MIN, min(GAIN_WEIGHT_MAX, int(shortfall * GAIN_WEIGHT_MAX)))
		out.append({
			"key": "poor_gain",
			"label": f"Gaining {adg:.2f} kg/day against a target of {target:.2f}",
			"detail": f"Over the last {_period(period_days)} days." + (" It is losing weight." if adg < 0 else ""),
			"weight": weight,
		})

	if losses >= 2:
		out.append({
			"key": "abortions",
			"label": f"{losses} pregnancies lost",
			"detail": "The last on " + str(facts["abortions"][-1]) + ".",
			"weight": 25 + 10 * (losses - 2),
		})
	elif losses == 1 and facts["abortions"][-1] >= getdate(add_days(today(), -365)):
		out.append({
			"key": "abortions",
			"label": "Lost a pregnancy this year",
			"detail": "On " + str(facts["abortions"][-1]) + ".",
			"weight": 10,
		})

	if repeats >= REPEAT_SERVICES:
		out.append({
			"key": "not_holding",
			"label": f"Served {repeats} times without holding",
			"detail": "Since she last conceived." if facts["last_conception"]
			          else "She has never held.",
			"weight": 15 + 5 * (repeats - REPEAT_SERVICES),
		})

	if open_days is not None and open_days > OPEN_DAYS_CONCERN:
		out.append({
			"key": "open",
			"label": f"{open_days} days open",
			"detail": f"Calved {facts['calvings'][-1]} and nothing has held since.",
			"weight": min(40, (open_days - OPEN_DAYS_CONCERN) // 30 * 8 + 8),
		})

	if facts["sick_days_year"] >= SICK_DAYS_CONCERN:
		out.append({
			"key": "sick",
			"label": f"{int(facts['sick_days_year'])} days ill this year",
			"detail": f"Across {facts['cases']} health case"
			          f"{'' if facts['cases'] == 1 else 's'}.",
			"weight": min(35, int(facts["sick_days_year"]) // 10 * 6),
		})

	if interval and interval > 450:
		out.append({
			"key": "interval",
			"label": f"{interval} days between calvings",
			"detail": "A year and a quarter of feed for one lactation.",
			"weight": min(30, (interval - 450) // 30 * 5 + 5),
		})

	if facts["lost_kg"] > 0:
		out.append({
			"key": "produce",
			"label": f"{int(facts['lost_kg'])} kg of milk lost to illness",
			"detail": "Recorded against her health cases.",
			"weight": min(20, int(facts["lost_kg"]) // 100 * 4 + 4),
		})

	return out


def _bars(facts, herd, open_days, target=None):
	"""Her figures beside the herd's, for the chart. Higher is worse on all but
	daily gain, which is set against the herd's target."""
	out = []
	if facts["period_adg"] is not None and target:
		out.append({
			"label": "Daily gain", "hers": _round(facts["period_adg"]), "herd": _round(target),
			"unit": "kg/d", "worse": facts["period_adg"] < target,
		})
	for key, label, hers, unit in (
		("calving_interval", "Calving interval", _interval(facts["calvings"]), "d"),
		("open_days", "Days open", open_days, "d"),
		("sick_days", "Days ill this year", facts["sick_days_year"], "d"),
	):
		theirs = herd.get(key)
		if hers is None or theirs is None:
			continue
		# Nought against nought is not a comparison, it is a blank bar taking up
		# the room the real ones need.
		if not flt(hers) and not flt(theirs):
			continue
		out.append({
			"label": label, "hers": round(flt(hers), 1), "herd": round(flt(theirs), 1),
			"unit": unit, "worse": flt(hers) > flt(theirs),
		})
	return out


def _years(facts):
	"""Her last five years, one row each — what happened and what it cost."""
	this_year = getdate(today()).year
	span = list(range(this_year - YEARS + 1, this_year + 1))
	rows = {
		y: {"year": y, "calvings": 0, "abortions": 0, "services": 0, "sick_days": 0}
		for y in span
	}
	for on in facts["calvings"]:
		if on.year in rows:
			rows[on.year]["calvings"] += 1
	for on in facts["abortions"]:
		if on.year in rows:
			rows[on.year]["abortions"] += 1
	for on in facts["services"]:
		if on.year in rows:
			rows[on.year]["services"] += 1
	for year, days in facts["sick_by_year"].items():
		if year in rows:
			rows[year]["sick_days"] = int(days)
	return [rows[y] for y in span]
