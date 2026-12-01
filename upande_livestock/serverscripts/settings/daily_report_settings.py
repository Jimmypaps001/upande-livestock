# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""daily_report_settings: split out of settings.daily_report (one endpoint per file); that module still
re-exports it, so the old dotted path resolves."""

import frappe

from upande_livestock.serverscripts.common.farm_modules import off_roles
from upande_livestock.serverscripts.common.envelope import guard_read, run


@frappe.whitelist()
def daily_report_settings():
	"""{ok, enabled, time "HH:MM", head, roles[], role_profiles[], last_sent,
	recipients[{user, full_name, email}], can_write, options{users, roles,
	role_profiles}}."""

	# Shared helpers live with the module this was split from; imported at call time because that module re-exports this one.
	from upande_livestock.serverscripts.settings.daily_report import DOCTYPE, _state

	def go():
		guard_read(DOCTYPE)
		return {
			"ok": True,
			**_state(),
			"can_write": bool(frappe.has_permission(DOCTYPE, "write")),
			"options": {
				"users": frappe.get_all(
					"User",
					filters={"enabled": 1, "name": ("not in", ("Administrator", "Guest")), "user_type": "System User"},
					fields=["name", "full_name"],
					order_by="full_name asc",
				),
				# FARM-TYPE: the other farm type's roles (the Milker, the milk lab) are not offered.
				"roles": [
					r for r in frappe.get_all("Role", filters={"disabled": 0}, pluck="name", order_by="name asc")
					if r not in off_roles()
				],
				"role_profiles": frappe.get_all("Role Profile", pluck="name", order_by="name asc"),
			},
		}

	return run(go, "livestock daily_report_settings failed")
