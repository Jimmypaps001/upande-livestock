# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Send today's daily livestock report now: the Send Now button (reports/daily_report)."""

import frappe
from frappe import _
from frappe.utils import today

from upande_livestock.serverscripts.common.envelope import run
from upande_livestock.serverscripts.reports import daily_report as report
from upande_livestock.serverscripts.reports.daily_report_preview import require_manager


@frappe.whitelist()
def send_daily_report():
	"""Send today's report now. Needs write on Livestock Settings or the Livestock Manager role."""

	def go():
		require_manager()
		count = report.send(today())
		if not count:
			frappe.throw(
				_("There is nobody to send it to. Choose a Livestock Head, a role or a role profile with at least one enabled user who has an email address.")
			)
		return {
			"ok": True,
			"sent": count,
			"message": _("The report was sent to {0} people.").format(count),
		}

	return run(go, "livestock daily report send_now failed")
