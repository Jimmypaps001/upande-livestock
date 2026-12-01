# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Feed a herd from the handset: what it would take, then do it.

Two steps the app's feed screen walks in order, behind one frozen path so the
phone does not have to know that manufacturing and issuing are separate
endpoints — or that they moved.

`action` selects the step:

  "info"        what the herd's programme requires and what the store holds
  "day"         how much of today's ration has gone out, and what is owed
  "manufacture" mix the TMR (a Work Order), which also issues it to the herd
  "issue"       issue an already-mixed quantity
  "manual"      mix and issue a tuned recipe for a head count the operator gave

`manufacture` takes a `portion`: the farm feeds twice a day, so 0.5 mixes and
issues half the ration and two runs make the day. The phone gets the suggested
portion from "day" rather than assuming a half — a herd already fed once is
owed the remainder, not another half.

The app previously reached `api.feeding` directly — the *unguarded* engine
underneath these endpoints — so a handset could manufacture feed and move stock
with no permission check at all. It went through this package's guarded
endpoints instead; that hole is why the engine is no longer whitelisted.
"""

import frappe

from upande_livestock.serverscripts.common.idempotency import idempotent
from upande_livestock.serverscripts.common import event_types
from upande_livestock.serverscripts.common.envelope import as_dict, run
from upande_livestock.serverscripts.feeding.feed_day_status import feed_day_status
from upande_livestock.serverscripts.feeding.feeding_program import feeding_program
from upande_livestock.serverscripts.feeding.issue_feed import issue_feed
from upande_livestock.serverscripts.feeding.manual_feed import manual_feed
from upande_livestock.serverscripts.feeding.manufacture_feed import manufacture_feed


@frappe.whitelist()
@idempotent
def record_feeding(payload=None):
	def go():
		d = as_dict(payload)
		action = (d.get("action") or "info").strip()
		herd = d.get("herd")
		if not herd:
			frappe.throw(frappe._("Which herd? `herd` is required."))

		if action == "info":
			return feeding_program(herd)
		if action == "day":
			return feed_day_status(herd)
		# Reading the programme stays open; giving feed out does not while the
		# farm has Feeding switched off (each endpoint below refuses it too).
		if action in ("manufacture", "issue", "manual"):
			event_types.assert_enabled("Feeding")
		if action == "manufacture":
			return manufacture_feed(
				herd,
				allow_shortage=d.get("allow_shortage", False),
				employee=d.get("employee"),
				portion=d.get("portion", 1.0),
				posting_date=d.get("posting_date"),
				bom_no=d.get("bom_no"),
				feed_session=d.get("feed_session"),
				override=d.get("override", False),
				# The web Feeding page sends a store and a batch per ingredient;
				# dropped here, the run silently used the engine's own choice.
				source_warehouse=d.get("source_warehouse"),
				source_by_item=d.get("source_by_item"),
				batch_by_item=d.get("batch_by_item"),
				# The group's typed day total, on a farm not feeding by head count.
				total_qty=d.get("total_qty"),
			)
		if action == "issue":
			return issue_feed(
				herd, d.get("qty"), employee=d.get("employee"), posting_date=d.get("posting_date")
			)
		if action == "manual":
			return manual_feed(
				{
					"herd": herd,
					"lines": d.get("lines"),
					"heads": d.get("heads"),
					"portion": d.get("portion"),
					"posting_date": d.get("posting_date"),
					"employee": d.get("employee"),
					# The recipe the operator tuned from. Left out, the tuned BOM
					# descends from the herd's registered one, not what was on screen.
					"base_bom": d.get("base_bom"),
					"total_qty": d.get("total_qty"),
				}
			)
		frappe.throw(
			frappe._(
				"{0} is not a feeding action. Known: info, day, manufacture, issue, manual."
			).format(action)
		)

	return run(go, "livestock mobile record_feeding failed")
