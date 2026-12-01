# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Post Material Issues for the livestock flows that consume stock.

Vaccination, deworming, treatment and service all take something out of a store.
They share one entry point here so the employee attribution, the failure policy and
the remark format cannot drift apart between them.

TWO THINGS THIS MODULE DELIBERATELY DOES:

1. It attributes every issue to an Employee, in both `custom_employee` and the
   `custom_employee_data` child table. This is not a nicety — this site runs a
   "PPE Issuance Assignment Creation" script on every Material Issue that requires
   exactly one employee in `custom_employee_data`, so an issue without it does not
   save at all. api/feeding.py carries the same workaround.

2. It never commits. api/feeding.py and api/assets.py call frappe.db.commit()
   mid-flow, which breaks the caller's ability to roll back a partially failed
   operation — api/operations._run() relies on that rollback. Committing is the
   caller's business, or the request's.

SHORT STOCK: THE RECORD STANDS, THE ISSUE WAITS, WHATEVER THE DAY. This module
once downgraded a failed issue to a warning, which produced 93 vaccinations and
25 health cases with not one gram of stock moved, and nobody noticed. It then
blocked the event instead, so a cow treated this morning could not be recorded
until the store caught up. Now an issue the store cannot cover is saved as a
draft Stock Entry: the event is recorded, nothing leaves the store that is not
there, and the draft sits on the Transactions page, named and dated, until
somebody posts it. Never silent: the caller's answer carries `stock_drafts`
(see envelope.run), and the page says so. An item the stores hold none of can
be recorded too: it is the extreme case of short.

A BACKDATED issue short on its day is a draft as well, dated the event's own day
(posting date and time set, `set_posting_time`), its remarks starting
BACKDATED_PREFIX and the Transactions page badging it. It used to block, on the
reasoning that a draft dated last month posted today would be a different
transaction; but the Transactions page posts a draft TODAY whatever day it
names (transactions.post_stock_draft), and in the desk ERPNext's own
negative-stock check on the draft's date applies when someone submits it, which
is the right gate. Backdated events do not move stock at all unless the store
was short that day (`backdate.suppresses_stock`): `placeholder_if_short` is the
draft for those, and issues nothing otherwise.

Every draft's remarks name the event and say "draft: store short on <date>; post
when stock is in", so someone reading the Stock Entry in the desk knows what it
is waiting for.

FEEDING follows the same rule where it issues stock for a herd, with the shortage
rules the feed engine already had for mixing:
  * `issue_feed` (and the engine's `feed_herd`) saves a short issue as a draft on the
    day fed, any day, and records the Feeding as waiting for stock.
  * `manual_feed` and `manufacture_feed` mix through `manufacture_herd_feed`: short
    TODAY the Work Order is made and its transfer is a draft (a "Feed run" on
    Transactions, posted by `complete_feed_run`); short on a PAST day the run is
    refused, naming the shortfall and the earliest date it works
    (`_availability.assert_can_cover_on`), unless `allow_shortage` is passed.
  * `manufacture_concentrate` stocks the store rather than feeding a herd, and
    refuses a run the stores cannot cover unless `allow_shortage` is passed.
Those two refusals are not events recorded after the fact (a mix is not
backdated history), so they were left as they are.

`check_availability` reports the gap before anything is written, so the answer
names the drug and the shortfall rather than surfacing a raw ERPNext
negative-stock error.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, today
from erpnext.stock.utils import get_stock_balance

from upande_livestock.serverscripts.common import cost_center as livestock_cost_center


def default_semen_item():
	return frappe.db.get_single_value("Livestock Settings", "semen_item")


# A Material Issue tells you stock left; it does not tell you why. Naming the
# reason on the Stock Entry Type means a storekeeper reading the stock ledger can
# see a deworming round without opening the document, and a report can group by
# it.
#
# EVERY EVENT IS ITS OWN TYPE: "Livestock " + the event type — Livestock
# Vaccination, Livestock Drying Off, Livestock Check Up — made the first time
# that event posts (and for every posting type on migrate), so a type the farm
# adds in Settings is labelled honestly without a code change. It replaced a
# hand-kept map where Drying Off shared "Animal Treatment" and a new event fell
# through to the bare "Material Issue".
EVENT_TYPE_PREFIX = "Livestock "

# The flows that are not events keep their own names. The two mixes are NOT
# Material Issues — each is the Manufacture leg of a Work Order — and they are
# two different jobs: a concentrate is mixed into the store as an input, a
# ration is mixed and eaten the same morning. Named to match SCP's "Chemical
# Mixing", the same shape of entry. Feeding is the feed engine's daily issue,
# not a recorded event.
STOCK_ENTRY_TYPES = {
	"Feeding": "Animal Feeding",
	"Calf Milk Feeding": "Calf Milk Feeding",
	"Concentrate Manufacture": "Concentrate Mixing",
	"Ration Manufacture": "Ration Mixing",
	"Shoat Treatment": "Livestock Shoat Treatment",
}
FALLBACK_TYPE = "Material Issue"
# The generic type to fall back on for the kinds that are not Material Issues.
# A Manufacture entry given "Material Issue" would not merely be labelled
# vaguely, it would be the wrong transaction — ERPNext reads purpose off the
# type — so the fallback has to follow the kind, not the module's majority.
FALLBACK_TYPES = {
	"Concentrate Manufacture": "Manufacture",
	"Ration Manufacture": "Manufacture",
}


def event_stock_entry_type(event_type):
	return f"{EVENT_TYPE_PREFIX}{event_type}"


def ensure_event_stock_entry_type(event_type):
	"""Make "Livestock <event type>" (a Material Issue) if it is missing; return it."""
	name = event_stock_entry_type(event_type)
	if not frappe.db.exists("Stock Entry Type", name):
		doc = frappe.new_doc("Stock Entry Type")
		doc.name = name
		doc.purpose = "Material Issue"
		doc.is_standard = 0
		doc.insert(ignore_permissions=True)
	return name


def ensure_event_stock_entry_types():
	"""after_migrate: a type for every event type set to post stock."""
	if not frappe.db.table_exists("Livestock Event Type") or not frappe.db.table_exists("Stock Entry Type"):
		return
	if not frappe.db.has_column("Livestock Event Type", "posts_stock_entry"):
		return
	for event_type in frappe.get_all("Livestock Event Type", filters={"posts_stock_entry": 1}, pluck="name"):
		ensure_event_stock_entry_type(event_type)
	frappe.db.commit()


# What the events posted under before each had its own type. Nothing posts
# under these now, but their entries are still the farm's livestock stock.
LEGACY_EVENT_TYPES = ("Vaccination", "Deworming", "Animal Treatment", "Animal Health Check", "Semen Issue")


def livestock_stock_entry_types():
	"""Every type this app posts or posted under: the events', the named
	flows' and the events' old ones."""
	names = set(STOCK_ENTRY_TYPES.values()) | set(LEGACY_EVENT_TYPES)
	names.update(
		frappe.get_all("Stock Entry Type", filters={"name": ["like", f"{EVENT_TYPE_PREFIX}%"]}, pluck="name")
	)
	return sorted(names)


# None of vaccination, deworming, treatment or service carries a time of day —
# only a Date field (LivestockEvent.event_date) — so a backdated issue has
# nothing of its own to be stamped with. `set_posting_time = 1` with no
# `posting_time` set is harmless today, since ERPNext fills the gap with "now",
# but "now" on a day months in the past is not a real time either, and a
# caller that ever runs this after midnight would post a past issue after a
# future one dated the day before. 06:00 is the farm's own convention for
# "when the day's stock work happens" — `_engine.FEED_RUN_TIME` uses the same
# value for the same reason; it is not shared as a single constant because
# importing it here would import `feeding._engine`, which already imports this
# module, and that is circular.
EVENT_POSTING_TIME = "06:00:00"

#: How a draft placeholder for a backdated issue starts its remarks. The Stock
#: Entry has no backdated field of its own; the Transactions page reads this
#: (and a posting date before the day the draft was made) to badge it.
BACKDATED_PREFIX = "BACKDATED placeholder: "

#: How every draft's remarks end (after the event it names).
DRAFT_SUFFIX = "draft: store short on {0}; post when stock is in"


def draft_remarks(remarks, posting_date=None, mark_backdated=True):
	"""The remarks a draft issue carries: the event it is for, and what it waits on.

	`mark_backdated=False` leaves the BACKDATED_PREFIX off, for a remark other
	screens match from its start (a feed issue); the Transactions page still
	badges such a draft by its posting date."""
	day = getdate(posting_date) if posting_date else getdate(today())
	text = "{0} - {1}".format(remarks, DRAFT_SUFFIX.format(frappe.utils.formatdate(day)))
	return BACKDATED_PREFIX + text if mark_backdated and day < getdate(today()) else text


def stock_entry_type_for(what):
	"""The named type for this kind of issue, or the generic one if unknown.

	An event type gets its own "Livestock <event>" type, made on first use.
	Falling back rather than throwing otherwise: an unknown kind should not stop
	a drug leaving the store, it should just be labelled less precisely.
	"""
	key = (what or "").strip()
	name = STOCK_ENTRY_TYPES.get(key)
	if name:
		return name if frappe.db.exists("Stock Entry Type", name) else FALLBACK_TYPES.get(key, FALLBACK_TYPE)
	if key and frappe.db.exists("Livestock Event Type", key):
		return ensure_event_stock_entry_type(key)
	return FALLBACK_TYPES.get(key, FALLBACK_TYPE)


def check_availability(rows, posting_date=None):
	"""Return the rows the store cannot cover, each with what is missing.

	Read-only. Quantities are summed per (item, warehouse) first, because two
	drug lines naming the same item out of the same store compete for one balance
	— checking them independently would clear a pair that together overdraws it.

	`posting_date` matters: Bin holds today's balance, but a back-dated issue is
	judged against the ledger as it stood then. A health case opened before its
	drug was delivered would otherwise pass a check on today's 24 units and be
	refused by ERPNext for having 0 on the day. When a past date is given the
	balance is read as of that date instead.
	"""
	historic = bool(posting_date) and getdate(posting_date) < getdate(today())
	demand = {}
	for r in rows or []:
		item, wh, qty = r.get("item_code"), r.get("warehouse"), flt(r.get("qty"))
		if not item or not wh or qty <= 0:
			continue
		demand[(item, wh)] = demand.get((item, wh), 0.0) + qty

	short = []
	for (item, wh), qty in demand.items():
		# The LEDGER's balance, today's included. Bin is a cache of it, and a
		# Bin can hold a count the ledger never received (stock loaded or copied
		# in as a bare number): ERPNext refuses to issue against the ledger, so
		# a check against Bin passed an issue that then failed deep inside the
		# Stock Entry with a valuation or negative-stock error nobody could act
		# on. Judged here, such a line is reported short and today's issue is
		# saved as a draft like any other short one.
		have = flt(get_stock_balance(item, wh, posting_date if historic else today()))
		if have + 1e-9 < qty:
			short.append(
				{
					"item_code": item,
					"item_name": frappe.db.get_value("Item", item, "item_name") or item,
					"warehouse": wh,
					"required": qty,
					"available": have,
					"short": qty - have,
					"uom": frappe.db.get_value("Item", item, "stock_uom") or "",
				}
			)
	return short


def shortage_message(short):
	return ", ".join(
		_("{0}: need {1:g} {2}, store has {3:g}").format(s["item_name"], s["required"], s["uom"], s["available"])
		for s in short
	)


def _employee_for(employee=None):
	return employee or frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name")


def issue_items(
	rows, remarks, company=None, posting_date=None, employee=None, what=None, herd=None, draft_if_short=False
):
	"""Post one Material Issue covering `rows`; return the Stock Entry name.

	`rows` is a list of dicts with item_code, qty and warehouse (batch_no and uom
	optional). Rows with no item or a non-positive qty are dropped — a form that
	leaves a drug line blank should not fail, it should issue nothing for it. If
	nothing usable survives, no Stock Entry is created and None is returned.

	Raises when the store cannot cover the rows, naming the drug and the gap,
	unless `draft_if_short`, when the entry is saved as a draft instead and noted
	for the answer (see the module docstring). A draft for a past day is a
	backdated placeholder: dated that day, its remarks marked.

	A row with no warehouse takes the event type's Default Store (`what`); if
	that is not set either the issue is refused naming the setting to fill.

	`herd` is which herd the round was for, and only decides the cost centre —
	see common/cost_center. Optional, because not every caller is about one
	herd; a round spanning two of them passes None and lands on the announced
	company fallback rather than charging one herd for the other's drugs.
	"""
	usable = [r for r in (rows or []) if r.get("item_code") and flt(r.get("qty")) > 0]
	if not usable:
		return None

	if any(not r.get("warehouse") for r in usable):
		from upande_livestock.serverscripts.common import event_items

		usable = [
			r if r.get("warehouse")
			else dict(r, warehouse=event_items.store_for(what, None, r["item_code"]))
			for r in usable
		]

	short = check_availability(usable, posting_date=posting_date)
	draft = bool(short) and draft_if_short
	if short and not draft:
		frappe.throw(
			_("The store cannot cover this issue on {0} — {1}.").format(
				posting_date or today(), shortage_message(short)
			),
			title=_("Not enough stock"),
		)

	company = (
		company
		or frappe.db.get_single_value("Livestock Settings", "custom_default_company")
		or frappe.defaults.get_user_default("company")
	)
	if not company:
		frappe.throw(_("No company configured (Livestock Settings > Default Company)."))

	employee = _employee_for(employee)
	if not employee:
		frappe.throw(
			_("No Employee is linked to your user ({0}). Link one before issuing stock.").format(
				frappe.session.user
			)
		)

	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = stock_entry_type_for(what)
	se.purpose = "Material Issue"
	se.company = company
	if posting_date:
		se.set_posting_time = 1
		se.posting_date = posting_date
		if getdate(posting_date) < getdate(today()):
			# See EVENT_POSTING_TIME. Only for a genuinely past date — a caller
			# that passes today's date explicitly (as a live issue may) keeps
			# stamping its real clock time, exactly as before.
			se.posting_time = EVENT_POSTING_TIME
	# See the module docstring: the PPE script requires exactly one employee here.
	if se.meta.has_field("custom_employee"):
		se.custom_employee = employee
	if se.meta.has_field("custom_employee_data"):
		row = se.append("custom_employee_data", {})
		row.employee = employee
		row.employee_name = frappe.db.get_value("Employee", employee, "employee_name")

	for r in usable:
		item = se.append("items", {})
		item.item_code = r["item_code"]
		item.qty = flt(r["qty"])
		item.s_warehouse = r["warehouse"]
		if r.get("batch_no"):
			item.batch_no = r["batch_no"]
		if r.get("uom"):
			item.uom = r["uom"]

	se.remarks = draft_remarks(remarks, posting_date) if draft else remarks
	# Drugs hit the same wall as feed: 219 Dairy Drugs carry no buying cost
	# centre and the company has no default, so ERPNext refuses the issue
	# outright. See common/cost_center for why this is a setting and not a
	# repair to 782 Item Defaults.
	livestock_cost_center.stamp(se, company, herd=herd)
	if draft:
		hold_valuation(se)
	else:
		allow_unvalued_lines(se)
	se.insert(ignore_permissions=True)
	if draft:
		note_draft(se, short)
		return se.name
	se.submit()
	return se.name


def placeholder_if_short(rows, remarks, posting_date, **kwargs):
	"""For a backdated record that moves no stock: a draft placeholder when the
	store could not have covered `rows` on `posting_date`, else None.

	Backdated events record what they used without posting it (see
	backdate.suppresses_stock) and that stays so when the store had it. When it
	did not, the issue is put down as a draft dated the event's day, waiting on
	the Transactions page to be completed. Returns the draft's name.
	"""
	what = kwargs.get("what")
	usable = []
	for r in rows or []:
		if not (r.get("item_code") and flt(r.get("qty")) > 0):
			continue
		if not r.get("warehouse"):
			from upande_livestock.serverscripts.common import event_items

			r = dict(r, warehouse=event_items.store_for(what, None, r["item_code"]))
		usable.append(r)
	if not usable or not check_availability(usable, posting_date=posting_date):
		return None
	return issue_items(usable, remarks=remarks, posting_date=posting_date, draft_if_short=True, **kwargs)


def hold_valuation(se):
	"""Let a draft save with no valuation rate on its lines.

	An item the store has never received has no rate, and ERPNext refuses even
	to SAVE an entry naming it — which is exactly the item a draft is waiting
	for. The draft is not costed; `release_valuation` clears this before it
	posts, so the posted entry is valued like any other.
	"""
	for d in se.items:
		d.allow_zero_valuation_rate = 1


def last_purchase_rate(item_code, company=None):
	"""What the item last cost to buy, per stock UOM, or 0 with no history.

	Item.last_purchase_rate first; failing that the newest submitted Purchase
	Receipt or Purchase Invoice line for the item (and company), by posting
	date. Rates are in company currency.
	"""
	rate = flt(frappe.db.get_value("Item", item_code, "last_purchase_rate"))
	if rate > 0:
		return rate
	best = None
	for parent, child in (("Purchase Receipt", "Purchase Receipt Item"), ("Purchase Invoice", "Purchase Invoice Item")):
		cond = "AND p.company = %(company)s" if company else ""
		rows = frappe.db.sql(
			f"""SELECT p.posting_date, p.posting_time, p.creation,
			           IF(c.base_net_rate > 0, c.base_net_rate, c.base_rate) / IF(c.conversion_factor > 0, c.conversion_factor, 1) AS rate
			    FROM `tab{child}` c JOIN `tab{parent}` p ON p.name = c.parent
			    WHERE c.item_code = %(item)s AND p.docstatus = 1 AND p.is_return = 0
			      AND IF(c.base_net_rate > 0, c.base_net_rate, c.base_rate) > 0 {cond}
			    ORDER BY p.posting_date DESC, p.posting_time DESC, p.creation DESC LIMIT 1""",
			{"item": item_code, "company": company},
			as_dict=True,
		)
		if rows:
			key = (str(rows[0].posting_date), str(rows[0].posting_time), str(rows[0].creation))
			if best is None or key > best[0]:
				best = (key, flt(rows[0].rate))
	return best[1] if best else 0.0


def note_warning(message):
	"""Remember something the answer must say aloud (see envelope.run)."""
	warnings = frappe.flags.get("livestock_stock_warnings") or []
	if message not in warnings:
		warnings.append(message)
	frappe.flags.livestock_stock_warnings = warnings


def warnings_made():
	warnings = frappe.flags.get("livestock_stock_warnings") or []
	frappe.flags.livestock_stock_warnings = []
	return warnings


def allow_unvalued_lines(se, zero_fallback=True):
	"""Cost a line the ledger has no value for at the item's last purchase price.

	A semen straw (or a drug) can sit in a store with a count but no cost: it
	was donated, opened as a bare quantity, or the store's ledger was
	rebuilt. Issuing it at nothing hides what it cost the farm, so the line is
	costed at what the item last cost to buy (`last_purchase_rate`). The Stock
	Entry re-derives outgoing rates from the ledger on every validate, so the
	rate is re-applied after that step, on this document only.

	Only an item with NO purchase history at all is issued at zero, using
	ERPNext's allow-zero-valuation flag, and the answer carries a warning
	naming it. A line the ledger CAN value is left alone, so costed stock
	keeps its cost.
	"""
	from erpnext.stock.stock_ledger import get_valuation_rate

	priced = {}
	for d in se.items:
		if not d.s_warehouse:
			continue
		try:
			rate = get_valuation_rate(
				d.item_code, d.s_warehouse, se.doctype, se.name, allow_zero_rate=True, company=se.company
			)
		except Exception:
			rate = 0
		if flt(rate):
			continue
		price = last_purchase_rate(d.item_code, se.company)
		if price > 0:
			priced[d.idx] = price
			d.basic_rate = price
			d.set_basic_rate_manually = 1
			d.allow_zero_valuation_rate = 0
		elif zero_fallback:
			d.allow_zero_valuation_rate = 1
			item_name = frappe.db.get_value("Item", d.item_code, "item_name") or d.item_code
			note_warning(
				_("{0} has no cost \u2014 issued at zero; set its valuation rate").format(item_name)
			)
	if priced:
		_keep_rates(se)


def _keep_rates(se):
	"""Re-apply the last-purchase rates after the Stock Entry resets outgoing ones."""
	original = se.set_rate_for_outgoing_items
	for d in se.items:
		if d.s_warehouse and d.get("set_basic_rate_manually"):
			d.flags.last_purchase_rate = flt(d.basic_rate)

	def wrapped(*args, **kwargs):
		original(*args, **kwargs)
		total = 0.0
		for d in se.items:
			rate = flt(d.flags.get("last_purchase_rate"))
			if d.s_warehouse and rate:
				d.basic_rate = rate
				d.basic_amount = flt(flt(d.transfer_qty) * rate, d.precision("basic_amount"))
			if d.s_warehouse and not d.t_warehouse:
				total += flt(d.basic_amount)
		return total

	se.set_rate_for_outgoing_items = wrapped


def release_valuation(se):
	for d in se.items:
		d.allow_zero_valuation_rate = 0


def note_draft(se, short):
	"""Remember a draft made this request, for the answer to carry."""
	note_draft_message(se, shortage_message(short))


def note_draft_message(se, message, label=None):
	"""As `note_draft`, with the shortage already in words. `label` names the
	draft when its own type would not (a feed run's draft is its transfer)."""
	drafts = frappe.flags.get("livestock_stock_drafts") or []
	drafts.append({"name": se.name, "stock_entry_type": label or se.stock_entry_type, "short": message})
	frappe.flags.livestock_stock_drafts = drafts


def drafts_made():
	"""The drafts this request made (and forget them)."""
	drafts = frappe.flags.get("livestock_stock_drafts") or []
	frappe.flags.livestock_stock_drafts = []
	return drafts


def try_issue_items(rows, remarks, what, **kwargs):
	"""issue_items(), downgrading any failure to a warning. Returns name or None.

	NOT the path for drugs or semen any more — those block, see the module
	docstring. This remains for callers where the stock posting is genuinely
	secondary to the record, and is kept separate so that choice has to be made
	deliberately rather than inherited.
	"""
	try:
		return issue_items(rows, remarks, **kwargs)
	except Exception as e:
		frappe.log_error(message=frappe.get_traceback(), title=f"Livestock {what} stock issue failed")
		frappe.msgprint(
			_("{0} was recorded, but the stock issue did not post: {1}").format(what, str(e)),
			alert=True,
			indicator="orange",
		)
		return None


def cancel_issues(names):
	"""Cancel the submitted Material Issues among `names`, putting the stock back,
	and delete the drafts among them, so nothing posts later for a record that
	no longer stands.

	A health case or a check-up cancelled used to leave its drug issue posted:
	the Stock Entry does not link back to the document that made it, so Frappe
	never asked. Blank names and entries already cancelled are passed over.
	"""
	for name in {n for n in names or () if n}:
		status = frappe.db.get_value("Stock Entry", name, "docstatus")
		if status == 0:
			discard_draft(name)
			continue
		if status != 1:
			continue
		issue = frappe.get_doc("Stock Entry", name)
		issue.flags.ignore_permissions = True
		issue.cancel()


def discard_draft(name):
	"""Delete a draft issue whose record was cancelled. `force`: the cancelled
	record (and its drug rows) still point at it."""
	if frappe.db.get_value("Stock Entry", name, "docstatus") == 0:
		frappe.delete_doc("Stock Entry", name, ignore_permissions=True, force=True)
