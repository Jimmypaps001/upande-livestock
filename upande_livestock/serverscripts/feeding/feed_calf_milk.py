"""Feed colostrum to calves picked one by one.

Herd feeding gives a herd one flat ration; calf milk is different: the person
chooses WHICH calves drink, and how much each gets, so the cost belongs to those
calves and not to a whole herd.

One Material Issue of the "Calf Milk Feeding" type per herd of calves (so each
herd's cost centre carries its own calves' milk), and one Feeding event per calf,
holding the calf's own quantity as a drug-issue row stamped with its issue. The
events are what an animal's page reads its costs from.

Guards Stock Entry (guard_stock): this moves real stock. The Feeding switch in
Settings > Events turns it off like every other feeding.
"""

import frappe
from frappe import _
from frappe.utils import flt

from upande_livestock.serverscripts.common import backdate, colostrum
from upande_livestock.serverscripts.common import cost_center as livestock_cost_center
from upande_livestock.serverscripts.common import event_types
from upande_livestock.serverscripts.common import stock as livestock_stock
from upande_livestock.serverscripts.common.choices import RETIRED_STATUSES
from upande_livestock.serverscripts.common.employee import employee_or_throw
from upande_livestock.serverscripts.common.envelope import as_dict, guard_stock, run
from upande_livestock.serverscripts.common.events import new_livestock_event

MAX_CALVES = 300
KINDS = ("Colostrum",)


def split_quantities(animals, qty_each=None, total=None, per_animal=None):
	"""kg per calf: what each was given, or the total shared equally.

	The shares are rounded to grams and the last calf takes the rounding, so the
	calves add up to the total that left the store."""
	if per_animal:
		return {a: round(flt(per_animal[a]), 3) for a in animals if flt(per_animal.get(a)) > 0}
	if flt(qty_each) > 0:
		return {a: round(flt(qty_each), 3) for a in animals}
	total = flt(total)
	if total > 0 and animals:
		share = round(total / len(animals), 3)
		out = {a: share for a in animals}
		out[animals[-1]] = round(total - share * (len(animals) - 1), 3)
		return out
	return {}


def _kind_stock():
	"""The milk item and the colostrum store it is held in."""
	if not (colostrum.milk_item() and colostrum.warehouse()):
		colostrum.ensure_setup()
	return colostrum.milk_item(), colostrum.warehouse()


def feed(d, employee=None):
	kind = d.get("kind") or "Colostrum"
	if kind not in KINDS:
		frappe.throw(_("Feed one of: {0}.").format(", ".join(KINDS)))
	animals = list(dict.fromkeys(a for a in (d.get("animals") or []) if a))
	if not animals:
		frappe.throw(_("Pick the calves that are fed."))
	if len(animals) > MAX_CALVES:
		frappe.throw(_("Feed at most {0} calves at once.").format(MAX_CALVES))
	per_animal = {k: v for k, v in (d.get("per_animal") or {}).items()}
	qty = split_quantities(animals, d.get("qty_each"), d.get("total_qty"), per_animal)
	if not qty:
		frappe.throw(_("Enter how much each calf is given, or the total to share."))
	animals = [a for a in animals if a in qty]

	rows = frappe.get_all(
		"Animal", filters={"name": ["in", animals]},
		fields=["name", "current_herd", "status", "disabled"], limit_page_length=0,
	)
	found = {r.name: r for r in rows}
	missing = [a for a in animals if a not in found]
	if missing:
		frappe.throw(_("Not an animal: {0}.").format(", ".join(missing)))
	gone = [a for a in animals if found[a].disabled or found[a].status in RETIRED_STATUSES]
	if gone:
		frappe.throw(_("No longer on the farm: {0}.").format(", ".join(gone)))

	item, warehouse = _kind_stock()
	if not (item and warehouse):
		frappe.throw(_("Set the milk item and the colostrum warehouse in Livestock Settings (Dairy tab)."))

	date, is_backdated = backdate.resolve(d, "posting_date")
	backdate.assert_not_future(date, _("Date fed"))
	backdate.assert_allowed(is_backdated)
	employee = employee_or_throw(employee or d.get("employee"))
	uom = frappe.db.get_value("Item", item, "stock_uom")
	colostrum.ensure_stock_entry_type()

	by_herd = {}
	for a in animals:
		by_herd.setdefault(found[a].current_herd, []).append(a)

	entries, events = [], []
	for herd, group in by_herd.items():
		total = round(sum(qty[a] for a in group), 3)
		entry = livestock_stock.issue_items(
			[{"item_code": item, "qty": total, "warehouse": warehouse}],
			remarks=f"Calf milk - {kind} - {len(group)} calf/calves - {total} {uom or ''}".strip(),
			posting_date=date, employee=employee, what="Calf Milk Feeding", herd=herd,
		)
		entries.append(entry)
		for animal in group:
			doc = new_livestock_event(
				{"animal": animal, "event_date": date, "operator": employee, "remarks": d.get("remarks")},
				"Feeding",
			)
			doc.current_herd = herd
			doc.stock_entry = entry
			note = f"Calf milk: {qty[animal]} {uom or ''} of {kind.lower()}".replace("  ", " ")
			doc.remarks = "\n".join(x for x in (doc.remarks, note) if x)
			doc.append("drug_issues", {
				"item_code": item, "qty": qty[animal], "uom": uom,
				"source_warehouse": warehouse, "stock_entry_ref": entry,
			})
			doc.insert(ignore_permissions=True)
			doc.submit()
			events.append(doc.name)

	return {
		"ok": True,
		"kind": kind,
		"item": item,
		"uom": uom,
		"posting_date": str(date),
		"calves": len(animals),
		"total_kg": round(sum(qty.values()), 3),
		"per_animal": [{"animal": a, "qty": qty[a]} for a in animals],
		"stock_entries": entries,
		"events": events,
	}


@frappe.whitelist()
def feed_calf_milk(payload):
	def go():
		event_types.assert_enabled("Feeding")
		guard_stock("Stock Entry")
		return feed(as_dict(payload))

	return run(go, "livestock feed_calf_milk failed")
