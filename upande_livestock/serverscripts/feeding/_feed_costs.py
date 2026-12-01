# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What each line of a herd's feed day costs, priced from the store it leaves.

The day sheet shows a unit cost beside every component and the line's cost
(quantity fed x unit cost), with a total per herd and for the day.

* The store: for a day already mixed, the warehouse its transfer took the item
  from; otherwise the store the feeding run would pick (`_engine._pick_source`,
  the same choice the mix makes).
* The rate: that store's `Bin.valuation_rate`; when the store holds none, the
  item's latest valuation rate (its last stock ledger entry, then
  `Item.valuation_rate`). Nothing found leaves the rate unknown (None), never 0,
  so a missing price does not read as free feed.
* The unit: rates are per STOCK unit and a day's line is in its recipe unit
  (hay is fed in kilograms and stocked in bales), so the rate is converted
  through the item's UOM conversion (1 recipe unit = cf stock units).

Read-only. Not an endpoint: `feed_actuals.feed_day_program` carries these
figures, shown only to a user who can read Item (stock values, as
`feed_in_store`).
"""

import frappe
from frappe.utils import flt

from upande_livestock.serverscripts.feeding import _engine

#: Money is rounded to the cent.
MONEY = 2


def currency():
	"""The feeding company's currency, for formatting the money."""
	import erpnext

	company = _engine._company()
	return (erpnext.get_company_currency(company) if company else None) or frappe.db.get_default("currency") or ""


def can_see_costs():
	"""Valuation rates are stock values: shown to whoever may read Item."""
	return bool(frappe.has_permission("Item", "read"))


def store_rate(item_code, warehouse):
	"""Valuation rate per stock unit in `warehouse`, else the item's latest; None if none."""
	if warehouse:
		rate = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "valuation_rate"))
		if rate > 0:
			return rate
	rate = latest_ledger_rate(item_code) or flt(frappe.db.get_value("Item", item_code, "valuation_rate"))
	return rate if rate > 0 else None


def latest_ledger_rate(item_code):
	"""The item's valuation rate on its latest stock ledger entry, any store; 0 if none."""
	last = frappe.db.sql(
		"""SELECT valuation_rate FROM `tabStock Ledger Entry`
		   WHERE item_code = %s AND is_cancelled = 0 AND valuation_rate > 0
		   ORDER BY posting_datetime DESC, creation DESC LIMIT 1""",
		item_code,
	)
	return flt(last[0][0]) if last else 0.0


def recipe_unit_factor(item_code, uom):
	"""Stock units in one `uom` of the item (1.0 when it is the stock unit)."""
	from erpnext.stock.get_item_details import get_conversion_factor

	if not uom:
		return 1.0
	return flt(get_conversion_factor(item_code, uom).get("conversion_factor")) or 1.0


def _mixed_from(stock):
	"""{item_code: warehouse} the day's transfer took each item from, if mixed."""
	transfer = (stock or {}).get("transfer_stock_entry")
	if not transfer:
		return {}
	rows = frappe.get_all(
		"Stock Entry Detail",
		filters={"parent": transfer, "parenttype": "Stock Entry"},
		fields=["item_code", "s_warehouse"],
		order_by="idx asc",
	)
	out = {}
	for r in rows:
		if r.s_warehouse and r.item_code not in out:
			out[r.item_code] = r.s_warehouse
	return out


def price_components(components, stock=None):
	"""Put `warehouse`, `unit_rate` (per recipe unit) and `cost` on each component.

	Returns the herd's total cost of what was fed (lines without a known rate
	add nothing; `unpriced` counts them).
	"""
	taken = _mixed_from(stock)
	stores = _engine._feed_source_warehouses()
	total, unpriced = 0.0, 0
	for c in components:
		cf = recipe_unit_factor(c["item_code"], c.get("uom"))
		wh = taken.get(c["item_code"])
		if not wh:
			wh = _engine._pick_source(c["item_code"], flt(c.get("actual_kg")) * cf, stores)[0]
		rate = store_rate(c["item_code"], wh)
		c["warehouse"] = wh
		c["unit_rate"] = flt(rate * cf, 4) if rate is not None else None
		c["cost"] = flt(c["unit_rate"] * flt(c.get("actual_kg")), MONEY) if rate is not None else None
		if c["cost"] is None:
			if flt(c.get("actual_kg")) > 0:
				unpriced += 1
		else:
			total += c["cost"]
	return flt(total, MONEY), unpriced
