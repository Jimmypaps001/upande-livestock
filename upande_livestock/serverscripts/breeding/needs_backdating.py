"""The animals whose herd their records do not support, and what to backdate.

Read-only. The rules live in common/needs_backdating.py; this is the one call
the desk banner, the animal page and the phone ask.
"""

import frappe

from upande_livestock.serverscripts.common import backdate
from upande_livestock.serverscripts.common import needs_backdating as nb
from upande_livestock.serverscripts.common.envelope import guard_read, run


@frappe.whitelist()
def needs_backdating(animal=None):
	"""{count, groups, rows, backdating_open, may_record}, optionally for one animal.

	Read-guarded on Livestock Event and Animal: the rows are breeding history
	about animals. `may_record` says whether this user may enter the records
	the rows ask for, so a reader who cannot is shown the list without buttons
	— and a page that hides the banner from them can ask the same map instead.
	"""

	def go():
		guard_read("Livestock Event")
		guard_read("Animal")
		found = nb.rows(animal or None)
		return {
			"ok": True,
			"count": len(found),
			"rows": found,
			"groups": nb.grouped(found),
			"backdating_open": backdate.window_open(),
			"may_record": bool(frappe.has_permission("Livestock Event", "create")),
		}

	return run(go, "livestock needs_backdating failed")
