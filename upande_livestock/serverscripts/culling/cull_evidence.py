# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The case for culling one animal, in figures."""

import frappe
from frappe.utils import add_days, date_diff, flt, getdate, today

from upande_livestock.serverscripts.common.animal import RETIRED_STATUSES, service_record
from upande_livestock.serverscripts.common.envelope import guard_read, run
from upande_livestock.serverscripts.common.gain import adg_between, herd_target_adg, latest_weight, weights_for
from upande_livestock.serverscripts.common.gain import period_days as _period


def _median(values):
	rows = sorted(v for v in values if v is not None)
	if not rows:
		return None
	mid = len(rows) // 2
	return rows[mid] if len(rows) % 2 else (rows[mid - 1] + rows[mid]) / 2.0


@frappe.whitelist()
def cull_evidence(animal=None, period_days=None):
	"""Her figures beside the herd's — calvings and conception rate (Kaitet),
	daily gain against the herd's target (Mutara) — her health history, and a
	sentence saying what they amount to.

	MEDIAN, NOT MEAN, and taken over the animals that have each measure. One
	nine-lactation matriarch drags a mean far enough that half the herd reads
	as below average, which is exactly the comparison this exists to make
	honest; and a maiden heifer counted as a zero calving interval would make
	every cow that has calved look good.

	It never returns a verdict. A productive cow or a fast-growing bull may
	still be culled — lame, bad-tempered, or the farm may simply need the
	space — so this says what is true and leaves the decision to a person.
	`was_productive` is there to be written on the record, not to block
	anything. Each measure appears only when there are figures for it, so a
	dairy cow with no weighings shows her breeding figures and a steer with no
	calvings shows his gain.
	"""

	def go():
		guard_read("Animal")
		if not animal:
			frappe.throw(frappe._("Select the animal."))

		her = frappe.db.get_value(
			"Animal", animal,
			["name", "burn_name", "current_herd", "sex", "date_of_birth", "status",
			 "parity", "last_calving_date", "is_capitalised", "asset_link"],
			as_dict=True,
		)
		if not her:
			frappe.throw(frappe._("{0} is not an animal on this farm.").format(animal))

		days = _period(period_days)
		adg = adg_between(weights_for(animal), add_days(today(), -days), today())
		target = herd_target_adg(her.current_herd)
		sick_days, cases = _health_history(animal)

		measures = []
		below = 0
		if (her.sex or "").strip().lower().startswith("f"):
			herd = frappe.get_all(
				"Animal",
				filters=[["status", "not in", list(RETIRED_STATUSES)], ["disabled", "=", 0],
				         ["sex", "=", "Female"]],
				fields=["name", "parity"], limit_page_length=0,
			)
			record = service_record([r.name for r in herd] + [her.name])
			med_parity = _median([flt(r.parity) for r in herd if flt(r.parity) > 0])
			med_rate = _median(
				[record[r.name]["conception_rate"] for r in herd if r.name in record]
			)
			her_rate = (record.get(her.name) or {}).get("conception_rate")
			for label, mine, theirs, unit in (
				("Calvings", flt(her.parity), med_parity, ""),
				("Conception rate", her_rate, med_rate, "%"),
			):
				if mine is None or theirs is None:
					continue
				is_below = mine < theirs
				below += 1 if is_below else 0
				measures.append({
					"label": label, "hers": mine, "herd": theirs,
					"unit": unit, "below": is_below,
				})
		breeding_measured, breeding_below = len(measures), below

		if adg is not None and target:
			is_below = adg < target
			below += 1 if is_below else 0
			measures.append({
				"label": f"Daily gain ({days} days)", "hers": round(adg, 3),
				"herd": round(target, 3), "unit": "kg/d", "below": is_below,
			})
		measured = len(measures)
		was_productive = measured > 0 and below == 0

		parts = []
		if breeding_measured:
			if breeding_below == 0:
				parts.append("She is at or above the herd on every breeding measure there is.")
			elif breeding_below == breeding_measured:
				parts.append("She is below the herd on every breeding measure there is.")
			else:
				parts.append(f"She is below the herd on {breeding_below} of {breeding_measured} breeding measures.")
		if adg is not None and target:
			parts.append(
				f"Gaining {adg:.2f} kg/day against a target of {target:.2f}." if adg < target
				else f"Gaining {adg:.2f} kg/day, at or above the target of {target:.2f}.")
		if parts:
			case = " ".join(parts)
		elif (her.sex or "").strip().lower().startswith("f"):
			case = "There are no figures on her yet to compare."
		else:
			case = "There are not enough weighings, or no gain target, to compare its gain."
		if cases:
			case += f" {int(sick_days)} days ill over {cases} health case{'' if cases == 1 else 's'} in the last year."

		cover = _cover(animal)
		insured = cover["state"] in ("insured", "expiring")
		return {
			"ok": True,
			"animal": her.name,
			"name": her.burn_name or her.name,
			"herd": her.current_herd,
			"status": her.status,
			"measures": measures,
			"below": below,
			"measured": measured,
			"was_productive": was_productive,
			"latest_weight_kg": latest_weight(animal),
			"period_adg": None if adg is None else round(adg, 3),
			"target_adg": None if not target else round(target, 3),
			"sick_days": sick_days,
			"health_cases": cases,
			"case": case,
			"book_value": _book_value(her.asset_link),
			"is_capitalised": bool(her.is_capitalised),
			"asset": her.asset_link,
			"policy": {"insurer": cover.get("insurer")} if insured else None,
			# Upande Asset cover decides whether the Claim route is offered.
			"cover": {"state": cover["state"], "sumInsured": cover.get("sumInsured")},
		}

	return run(go, "livestock cull_evidence failed")


def _health_history(animal):
	"""Days under treatment, and the number of cases, over the last year."""
	year_ago = getdate(add_days(today(), -365))
	days, cases = 0.0, 0
	for row in frappe.db.sql(
		"""SELECT opened_date, closed_date, duration_days FROM `tabLivestock Health Case`
		   WHERE docstatus = 1 AND animal = %s AND opened_date >= %s""",
		(animal, year_ago), as_dict=True,
	):
		cases += 1
		if row.duration_days:
			days += flt(row.duration_days)
		else:
			end = getdate(row.closed_date) if row.closed_date else getdate(today())
			days += max(date_diff(end, getdate(row.opened_date)), 0)
	return days, cases


def _book_value(asset):
	"""What her Asset is worth today, depreciation included.

	Read off the Asset because Animal's own `current_book_value` was written
	once, at purchase, and never depreciated — and was 0 on every animal the
	asset migration carried over. Not capitalised means nothing on the books.
	"""
	if not asset:
		return 0.0
	from erpnext.assets.doctype.asset.asset import get_asset_value_after_depreciation

	return flt(get_asset_value_after_depreciation(asset))


def _cover(animal):
	from upande_livestock.serverscripts.common import asset_cover

	return asset_cover.cover_for_animal(animal)
