# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What one animal costs and earns over a period.

Nothing is stored per animal: the figures are derived from what the farm does
record. Milk sold is shared among the cows milked, a herd's feeding among the
animals it holds, and a treatment or dose recorded against this animal is hers
alone. Each figure says which it is, Derived or Actual (see common/animal_money).

A fixed handful of queries however many animals the farm has: the animal, her
herd's head count, the events that touch her or her herd, their stock entries and
rates in one read each, and the herd's milk recordings. Open her page and it is
one call; nothing here loops per animal.

Guards Animal for reading, and the stores' figures: Stock Entry read, or the
Livestock Accountant / Accounts Manager by role (money.guard_finances). The
figures are computed with get_all, so the role gate is the whole permission.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate

from upande_livestock.serverscripts.common import animal_money as money
from upande_livestock.serverscripts.common import colostrum, herd_movement
from upande_livestock.serverscripts.common.choices import RETIRED_STATUSES
from upande_livestock.serverscripts.common.envelope import run
from upande_livestock.serverscripts.milking.milk_by_herd import window

MAX_LINES = 200


def _entries(names):
	if not names:
		return {}
	rows = frappe.get_all(
		"Stock Entry",
		filters={"name": ["in", list(names)], "docstatus": 1},
		fields=["name", "stock_entry_type", "total_outgoing_value", "posting_date"],
		limit_page_length=0,
	)
	return {r.name: r for r in rows}


def _rates(names):
	"""(entry, item) -> value per unit, from the issue's own lines."""
	if not names:
		return {}
	rows = frappe.get_all(
		"Stock Entry Detail",
		filters={"parent": ["in", list(names)]},
		fields=["parent", "item_code", "qty", "valuation_rate", "basic_rate", "basic_amount"],
		limit_page_length=0,
	)
	out = {}
	for r in rows:
		rate = flt(r.valuation_rate) or flt(r.basic_rate) or (flt(r.basic_amount) / flt(r.qty) if flt(r.qty) else 0)
		out[(r.parent, r.item_code)] = rate
	return out


def gather(animal, start, end):
	"""The rows the money folds are made from, for `animal` between the dates."""
	row = frappe.db.get_value(
		"Animal", animal, ["name", "current_herd", "sex", "status", "disabled"], as_dict=True
	)
	if not row:
		frappe.throw(_("{0} is not an animal.").format(animal))
	herd = row.current_herd
	head_count = (
		frappe.db.count("Animal", {"current_herd": herd, "disabled": 0, "status": ["not in", RETIRED_STATUSES]})
		if herd else 0
	) or 1

	herd_level = "(current_herd = %(herd)s AND IFNULL(animal, '') = '')" if herd else "0"
	events = frappe.db.sql(
		f"""SELECT name, event_type, event_date, animal, current_herd, stock_entry
		    FROM `tabLivestock Event`
		    WHERE docstatus = 1 AND IFNULL(stock_entry, '') != '' AND IFNULL(reference_doctype, '') = ''
		      AND event_date BETWEEN %(start)s AND %(end)s
		      AND (animal = %(animal)s OR {herd_level})""",
		{"animal": animal, "herd": herd, "start": start, "end": end}, as_dict=True,
	)
	# Health cases and check-ups keep their drugs on their own document (the
	# timeline event is a mirror and owns no stock).
	extra = []
	for doctype, date_field, stock_field, label in (
		("Livestock Health Case", "opened_date", "drug_stock_entry", "Treatment"),
		("Livestock Diagnosis", "diagnosis_date", "stock_entry", "Health check"),
	):
		for r in frappe.get_all(
			doctype,
			filters={"animal": animal, "docstatus": 1, date_field: ["between", [start, end]],
			         stock_field: ["is", "set"]},
			fields=["name", date_field, stock_field],
			limit_page_length=0,
		):
			extra.append({
				"name": r.name, "event_type": label, "event_date": r.get(date_field),
				"animal": animal, "current_herd": herd, "stock_entry": r.get(stock_field),
			})
	all_events = list(events) + extra
	names = {e["stock_entry"] for e in all_events}
	entries = _entries(names)

	drugs = {}
	if events:
		for d in frappe.get_all(
			"Livestock Drug Issue",
			filters={"parenttype": "Livestock Event", "parent": ["in", [e["name"] for e in events]]},
			fields=["parent", "item_code", "qty"],
			limit_page_length=0,
		):
			drugs.setdefault(d.parent, []).append(d)

	per_entry = {}
	if names:
		for r in frappe.db.sql(
			"""SELECT stock_entry, COUNT(*) FROM `tabLivestock Event`
			   WHERE docstatus = 1 AND stock_entry IN %(names)s GROUP BY stock_entry""",
			{"names": tuple(names)},
		):
			per_entry[r[0]] = r[1]

	recordings = []
	milked = row.sex == "Female" and herd in herd_movement.milking_herds() and row.status == "Active"
	if milked:
		recordings = frappe.get_all(
			"Milk Recording",
			filters={"herd": herd, "docstatus": 1, "recording_date": ["between", [start, end]]},
			fields=["name", "recording_date", "milk_revenue", "net_yield_kg", "cows_milked", "milk_purpose"],
			limit_page_length=0,
		)
		recordings = [r for r in recordings if colostrum.purpose_of(r.milk_purpose) == colostrum.NORMAL]
	return {
		"animal": row, "head_count": head_count, "events": all_events, "entries": entries,
		"rates": _rates(names), "drugs": drugs, "per_entry": per_entry,
		"recordings": recordings, "milked": milked,
	}


def build(g, start, end):
	days = [str(add_days(start, i)) for i in range(date_diff(end, start) + 1)]
	income = money.income_lines(g["recordings"], g["milked"])
	costs = money.cost_lines(
		g["events"], g["entries"], g["rates"], g["drugs"], g["per_entry"], g["head_count"],
		colostrum.CALF_MILK_TYPE,
	)
	folded = money.fold(income, costs, days)
	lines = sorted(
		[dict(l, type="income") for l in income] + [dict(l, type="cost") for l in costs],
		key=lambda l: l["date"], reverse=True,
	)[:MAX_LINES]
	return {
		"herd": g["animal"].current_herd,
		"head_count": g["head_count"],
		"earns_milk_income": bool(g["milked"]),
		"days": len(days),
		**folded,
		"lines": lines,
	}


@frappe.whitelist()
def animal_finances(animal=None, from_date=None, to_date=None):
	def go():
		money.guard_finances()
		if not animal:
			frappe.throw(_("Which animal?"))
		start, end = window(from_date, to_date)
		out = build(gather(animal, start, end), start, end)
		out["currency"] = frappe.db.get_value(
			"Company", frappe.db.get_single_value("Livestock Settings", "custom_default_company"), "default_currency"
		) if frappe.db.get_single_value("Livestock Settings", "custom_default_company") else None
		return {"ok": True, "animal": animal, "from_date": str(start), "to_date": str(end), **out}

	return run(go, "livestock animal_finances failed")
