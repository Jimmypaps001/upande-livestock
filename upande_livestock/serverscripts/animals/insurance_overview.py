# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Insurance page: cover stats and one row per animal, read from Upande Asset."""

import frappe

from upande_livestock.serverscripts.common import insurance_cover
from upande_livestock.serverscripts.common.envelope import run


@frappe.whitelist()
def insurance_overview():
	def go():
		insurance_cover.guard_cover()
		return {"ok": True, **insurance_cover.overview()}

	return run(go, "livestock insurance_overview failed")
