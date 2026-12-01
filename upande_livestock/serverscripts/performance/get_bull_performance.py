# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""One herd's animals ranked by average daily gain (see bull_performance)."""

import frappe

from upande_livestock.serverscripts.common.envelope import guard_read
from upande_livestock.serverscripts.common.gain import DEFAULT_PERIOD_DAYS, herd_target_adg
from upande_livestock.serverscripts.common.gain import period_days as _period
from upande_livestock.serverscripts.performance.bull_performance import _round, active_animals, herd_rows


@frappe.whitelist()
def get_bull_performance(herd: str, period_days: int = DEFAULT_PERIOD_DAYS) -> dict:
	guard_read("Animal")
	days = _period(period_days)
	herd_class, target_adg = None, None
	if frappe.db.exists("Herds", herd):
		herd_class = frappe.db.get_value("Herds", herd, "herd_class")
		target_adg = herd_target_adg(herd)

	rows = herd_rows(herd, active_animals(herd), days)

	ranked = sorted((r for r in rows if r["period_adg"] is not None), key=lambda r: -r["period_adg"])
	previous, previous_rank = None, 0
	for i, r in enumerate(ranked, start=1):
		if r["period_adg"] != previous:
			previous, previous_rank = r["period_adg"], i
		r["rank"] = previous_rank
		r["below_target"] = None if target_adg is None else r["period_adg"] < target_adg
	unranked = sorted((r for r in rows if r["period_adg"] is None), key=lambda r: r["label"])

	weights = [r["latest_weight_kg"] for r in rows if r["latest_weight_kg"] is not None]
	gains = [r["period_adg"] for r in ranked]
	return {
		"herd": herd,
		"herd_class": herd_class,
		"target_adg_kg": target_adg,
		"period_days": days,
		"summary": {
			"head_count": len(rows),
			"avg_weight_kg": _round(sum(weights) / len(weights), 1) if weights else None,
			"avg_period_adg": _round(sum(gains) / len(gains)) if gains else None,
		},
		"rows": ranked + unranked,
	}
