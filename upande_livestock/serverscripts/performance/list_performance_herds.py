# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The herds Bull Performance can rank."""

import frappe

from upande_livestock.serverscripts.common.animal import live_herd_count
from upande_livestock.serverscripts.common.envelope import guard_read
from upande_livestock.serverscripts.performance.bull_performance import PERFORMANCE_CLASSES, active_animals


@frappe.whitelist()
def list_performance_herds() -> list:
	guard_read("Animal")
	herds = frappe.get_all(
		"Herds",
		filters={"herd_class": ["in", PERFORMANCE_CLASSES]},
		fields=["name", "herd_class"],
		order_by="herd_class asc, name asc",
	)
	# A Breeding herd (a mating group) counts its bulls only: the cows running
	# with them are not ranked.
	return [
		{
			"herd": h.name,
			"herd_class": h.herd_class,
			"head_count": len(active_animals(h.name)) if h.herd_class == "Breeding" else live_herd_count(h.name),
		}
		for h in herds
	]
