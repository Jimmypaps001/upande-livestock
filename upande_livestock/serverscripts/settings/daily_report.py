# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Daily Report controls on the Settings page.

Read and save for the Daily Report tab of Livestock Settings, which the generic
settings endpoints leave out (see `_shared.DAILY_REPORT_PREFIX`).

Saving writes the named fields and the two child lists directly, never the
whole Single: a full save coerces every unset Int to 0 and switches off the age
and interval guards (see save_livestock_settings). The last-sent date is not
writable from here; only the sender sets it (a site default, outside the form).
"""

import frappe
from frappe.utils import cint, get_time

from upande_livestock.serverscripts.reports import daily_report

DOCTYPE = "Livestock Settings"
LISTS = {
	"roles": ("daily_report_roles", "Livestock Report Role", "role", "Role"),
	"role_profiles": ("daily_report_role_profiles", "Livestock Report Role Profile", "role_profile", "Role Profile"),
}


def _state():
	doc = frappe.get_single(DOCTYPE)
	send_time = doc.get("daily_report_time") or daily_report.DEFAULT_SEND_TIME
	return {
		"enabled": cint(doc.get("daily_report_enabled")),
		"time": str(get_time(send_time))[:5],
		"head": doc.get("daily_report_head") or "",
		"roles": [r.role for r in doc.get("daily_report_roles") or []],
		"role_profiles": [r.role_profile for r in doc.get("daily_report_role_profiles") or []],
		"last_sent": str(daily_report.last_sent() or "") or None,
		"recipients": daily_report.recipients(doc),
	}






# Endpoints split out into their own modules (one endpoint per file); re-exported so the old dotted paths resolve.
from upande_livestock.serverscripts.settings.daily_report_settings import daily_report_settings  # noqa: E402,F401
from upande_livestock.serverscripts.settings.save_daily_report_settings import save_daily_report_settings  # noqa: E402,F401
