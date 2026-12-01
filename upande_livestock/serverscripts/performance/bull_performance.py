# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Bull Performance: the animals of one herd ranked by average daily gain.

Three gains are reported per animal. *Period* ADG (over a window, 90 days by
default) is the ranking figure; *herd* ADG runs from its first weighing in this
herd; *lifetime* ADG from birth weight, or its first weighing. An animal with
fewer than two weighings in the period has no period ADG (None, never 0), is
not ranked and is listed last.

The shared arithmetic lives here; the two endpoints are
performance/get_bull_performance.py and performance/list_performance_herds.py
(one endpoint per file, named for it — tests/test_deployability.py).
"""

import frappe
from frappe.utils import add_days, date_diff, getdate, today

from upande_livestock.serverscripts.common.animal import RETIRED_STATUSES
from upande_livestock.serverscripts.common.gain import (  # noqa: F401 — DEFAULT_PERIOD_DAYS is re-exported
	DEFAULT_PERIOD_DAYS,
	adg_between,
	weights_for_many,
)

PERFORMANCE_CLASSES = ("Fattening", "Breeding", "Calf")


def _round(value, places=3):
	return None if value is None else round(value, places)


def herd_rows(herd, animals, period_days):
	"""Per-animal rows, unsorted and unranked."""
	names = [a.name for a in animals]
	weighings = weights_for_many(names, birth=False)
	lifetime = weights_for_many(names)
	in_herd = weights_for_many(names, herd=herd)
	end = getdate(today())
	start = add_days(end, -period_days)
	rows = []
	for a in animals:
		latest = weighings[a.name][-1] if weighings[a.name] else None
		rows.append({
			"animal": a.name,
			"label": a.burn_name or a.name,
			"latest_weight_kg": latest[1] if latest else None,
			"latest_weight_date": str(latest[0]) if latest else None,
			"days_since_weighing": date_diff(end, latest[0]) if latest else None,
			"period_adg": _round(adg_between(weighings[a.name], start, end)),
			"herd_adg": _round(adg_between(in_herd[a.name])),
			"lifetime_adg": _round(adg_between(lifetime[a.name])),
			"rank": None,
			"below_target": None,
		})
	return rows


def active_animals(herd):
	"""The herd's live animals — in a Breeding herd (a mating group) the bulls only:
	the cows running with them are not ranked as bulls."""
	filters = {"current_herd": herd, "docstatus": ["!=", 2], "disabled": 0, "status": ["not in", RETIRED_STATUSES]}
	if frappe.db.get_value("Herds", herd, "herd_class") == "Breeding":
		filters["sex"] = "Male"
	return frappe.get_all(
		"Animal",
		filters=filters,
		fields=["name", "burn_name", "date_of_birth", "birth_weight_kg"],
	)
