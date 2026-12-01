# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""How much of today's ration a herd has had, and what is left to mix.

The farm feeds in two runs a day, so a screen showing only "the day needs 5,106
kg" cannot tell an operator whether the morning has happened. This answers the
question the operator actually has: what is owed now.

It reads what was issued rather than what was planned. Every feeding posts a
Material Issue of the ration item through `_issue_feed`, so the day's issues
against this herd's ration item are what the animals actually got — including a
run someone entered by hand, and including a day that did not go to plan.

`suggested_portion` is a default, not a rule. It offers half the day when
nothing has gone out yet and the remainder afterwards, and it never goes below
zero. Nothing refuses a portion that makes the day add up differently: a herd
that ate more this morning is a fact to record, not an error.

Read-guarded on Herds.
"""

import frappe
from frappe.utils import flt, getdate, today

from upande_livestock.serverscripts.common.envelope import guard_read, run
from upande_livestock.serverscripts.feeding import _engine as feeding
from upande_livestock.serverscripts.feeding._head_count import feed_by_head_count_on

# What the farm feeds in a day, so a fresh day offers a half rather than the lot.
RUNS_PER_DAY = 2


def _issues_on(item_code, herd, day):
	"""Feed runs against this herd's ration item eaten on `day`, one row per
	Stock Entry, from the stock ledger.

	Matched on the ration item and the day, not on the Livestock Event: the
	event is written after the issue and a failure between the two would make
	the feed look un-issued when the store had already given it out.

	A run fed when the store was short counts on the day it was eaten: while it
	waits, by its draft transfer (dated that day, with the Work Order's
	quantity); once posted on a later day, by the issue's "- fed <day>" remark
	(`_engine._post_feed_issue`) — and not on the day it happened to post.

	Shared by `_issued_today` (sums the qty, for today's screen) and
	`runs_already_posted` (counts the rows, for `_engine`'s same-day stagger)
	so the two questions are always answered from the same set of runs — they
	can never disagree about what already happened on a given day.
	"""
	day = getdate(day)
	# The whole herd, as _engine._issue_feed writes it: a bare substring let
	# herd "0-2" count herd "10-2"'s runs.
	args = {"item": item_code, "day": day, "herd": f"Animal feeding - {herd} - %", "fed": f"% - fed {day}"}
	issued = frappe.db.sql(
		"""SELECT se.name, IFNULL(SUM(sed.qty), 0) AS qty
		   FROM `tabStock Entry Detail` sed
		   JOIN `tabStock Entry` se ON se.name = sed.parent
		   WHERE se.docstatus = 1
		     AND se.purpose = 'Material Issue'
		     AND sed.item_code = %(item)s
		     AND se.remarks LIKE %(herd)s
		     AND ((DATE(se.posting_date) = %(day)s AND se.remarks NOT LIKE '%% - fed %%')
		          OR se.remarks LIKE %(fed)s)
		   GROUP BY se.name""",
		args,
		as_dict=True,
	)
	# Work Order.custom_herd is this app's own field (common/custom_fields),
	# made on every migrate.
	waiting = frappe.db.sql(
		"""SELECT t.name, wo.qty AS qty
		   FROM `tabStock Entry` t
		   JOIN `tabWork Order` wo ON wo.name = t.work_order
		   WHERE t.docstatus = 0
		     AND t.purpose = 'Material Transfer for Manufacture'
		     AND wo.docstatus = 1
		     AND wo.custom_herd = %(herd_name)s
		     AND wo.production_item = %(item)s
		     AND DATE(t.posting_date) = %(day)s""",
		dict(args, herd_name=herd),
		as_dict=True,
	)
	return list(issued) + list(waiting)


def _issued_today(item_code, herd):
	"""Ration units issued to this herd today, from the stock ledger."""
	return sum(flt(r.qty) for r in _issues_on(item_code, herd, today()))


def runs_already_posted(item_code, herd, posting_date):
	"""How many Material Issue runs already stand for this herd's ration item
	on `posting_date`.

	`_engine.manufacture_herd_feed` calls this to work out where a new
	backdated run falls in that day's sequence, so it can post at a later
	time than the one before it — see `_engine._run_posting_time`. This reuses
	`_issues_on`'s exact matching rather than a second, separately-written
	count, so this and `_issued_today`/the day screen can never disagree about
	what already happened on that date.
	"""
	return len(_issues_on(item_code, herd, getdate(posting_date)))


def _session(herd, issued):
	"""The day's session state (Not fed / Half fed / Fully fed); a day fed before sessions counts as full."""
	from upande_livestock.serverscripts.feeding import _sessions

	return _sessions.session_state(herd, today(), legacy_fed=issued > 0)


@frappe.whitelist()
def feed_day_status(herd):
	def go():
		guard_read("Herds")
		herd_doc, bom, heads = feeding._herd_bom(herd)
		per_head = flt(bom.quantity) or 1.0
		day_qty = per_head * heads

		issued = _issued_today(bom.item, herd)
		remaining = max(day_qty - issued, 0.0)
		runs_done = 0 if not issued else round(issued / (day_qty / RUNS_PER_DAY)) if day_qty else 0

		if remaining <= 0:
			suggested = 0.0
		elif issued <= 0:
			suggested = 1.0 / RUNS_PER_DAY
		else:
			suggested = remaining / day_qty

		# A BOM UNIT IS A KILOGRAM, so these four are the same numbers as the
		# four above them and are kept only because the screen reads them.
		#
		# They used to be `sum(BOM lines) * ` each quantity, which was right when
		# a BOM produced "one meal" and its unit was a count: the day was N meals
		# and the weight of a meal converted it. That shape was abandoned —
		# ERPNext overwrites BOM.uom with the item's stock UOM on every save, so
		# the meal never survived and every ration ended up stating 1 kg. The
		# multiplication then became a multiply-by-one and stopped being visible.
		#
		# It came back the moment the rations carried their real weights: a herd
		# of 29 calves owed 87 kg was told it still had 261 kg to come.
		return {
			"ok": True,
			"herd": herd,
			"heads": heads,
			"ration_item": bom.item,
			"runs_per_day": RUNS_PER_DAY,
			"day_qty": day_qty,
			"issued_today": issued,
			"remaining_today": remaining,
			"runs_done": runs_done,
			"suggested_portion": round(suggested, 4),
			"per_head_kg": per_head,
			"day_kg": day_qty,
			"issued_kg": issued,
			"remaining_kg": remaining,
			"complete": remaining <= 0,
			# Full day / Half day: what the sessions say is fed and what may be chosen next.
			"session": _session(herd, issued),
			# Off, every figure above is a suggestion and the operator types
			# the group's total (`_head_count`).
			"feed_by_head_count": feed_by_head_count_on(),
		}

	return run(go, "livestock feed_day_status failed")
