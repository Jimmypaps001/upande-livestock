# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""save_daily_report_settings: split out of settings.daily_report (one endpoint per file); that module still
re-exports it, so the old dotted path resolves."""

import frappe
from frappe import _
from frappe.utils import cint, get_time
from upande_livestock.serverscripts.common.envelope import as_dict, run
from upande_livestock.serverscripts.reports import daily_report


@frappe.whitelist()
def save_daily_report_settings(payload=None):
	"""Change any of {enabled, time "HH:MM", head, roles[], role_profiles[]};
	fields left out are untouched. Returns the stored state."""

	# Shared helpers live with the module this was split from; imported at call time because that module re-exports this one.
	from upande_livestock.serverscripts.settings.daily_report import DOCTYPE, LISTS, _state

	def go():
		if not frappe.has_permission(DOCTYPE, "write"):
			frappe.throw(_("You are not permitted to change {0}.").format(DOCTYPE), frappe.PermissionError)
		d = as_dict(payload)
		if not isinstance(d, dict) or not d:
			frappe.throw(_("Nothing to save."))

		scalars = {}
		if "enabled" in d:
			scalars["daily_report_enabled"] = 1 if cint(d["enabled"]) else 0
		if "time" in d:
			try:
				t = get_time(str(d["time"]))
			except Exception:
				frappe.throw(_("{0} is not a time. Use hours and minutes, like 18:00.").format(d["time"]))
			if t > daily_report.LATEST_SEND_TIME:
				frappe.throw(_("The report cannot be sent after 23:45. Choose an earlier time."))
			scalars["daily_report_time"] = str(t)
		if "head" in d:
			head = (d["head"] or "").strip()
			if head and not frappe.db.exists("User", head):
				frappe.throw(_("There is no user called {0}.").format(head))
			scalars["daily_report_head"] = head or None
		lists = {}
		for key, (fieldname, child, col, target) in LISTS.items():
			if key not in d:
				continue
			names = d[key] or []
			if not isinstance(names, list):
				frappe.throw(_("The {0} have to be a list.").format(key.replace("_", " ")))
			names = list(dict.fromkeys(str(n).strip() for n in names if str(n).strip()))
			for n in names:
				if not frappe.db.exists(target, n):
					frappe.throw(_("There is no {0} called {1}.").format(target, n))
			lists[key] = names

		for fieldname, value in scalars.items():
			frappe.db.set_single_value(DOCTYPE, fieldname, value)
		for key, names in lists.items():
			fieldname, child, col, _target = LISTS[key]
			frappe.db.delete(child, {"parent": DOCTYPE, "parenttype": DOCTYPE, "parentfield": fieldname})
			for i, n in enumerate(names, start=1):
				row = frappe.new_doc(child)
				row.update({col: n})
				row.parent, row.parenttype, row.parentfield, row.idx = DOCTYPE, DOCTYPE, fieldname, i
				row.insert(ignore_permissions=True)
		frappe.clear_document_cache(DOCTYPE, DOCTYPE)
		return {"ok": True, **_state()}

	return run(go, "livestock save_daily_report_settings failed")
