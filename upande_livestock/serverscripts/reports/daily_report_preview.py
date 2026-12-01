# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The daily livestock report's HTML for a date, without sending it (reports/daily_report)."""

import frappe
from frappe import _
from frappe.utils import getdate, today

from upande_livestock.serverscripts.common.envelope import run
from upande_livestock.serverscripts.reports import daily_report as report


def require_manager():
	"""Preview and Send Now are for those who can change the settings: the
	preview names the recipients, whose emails a reader must not see."""
	roles = set(frappe.get_roles())
	if frappe.has_permission(report.DOCTYPE, "write") or roles & {"Livestock Manager", "System Manager"}:
		return
	frappe.throw(_("You are not permitted to change {0}.").format(report.DOCTYPE), frappe.PermissionError)


@frappe.whitelist()
def daily_report_preview(date=None):
	"""The report's HTML for `date` (today by default), without sending it."""

	def go():
		require_manager()
		day = getdate(date or today())
		ctx = report.build_context(day)
		return {
			"ok": True,
			"date": str(day),
			"subject": report.subject(day, ctx),
			"html": report.render(ctx),
			"recipients": report.recipients(),
		}

	return run(go, "livestock daily report preview failed")
