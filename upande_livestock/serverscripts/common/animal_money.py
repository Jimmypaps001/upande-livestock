"""The money side of one animal, folded from rows already read.

Pure functions (no queries) so the sharing rules can be tested to the cent; the
`animals.animal_finances` endpoint reads the rows and calls these.

THE RULES, because the farm has no per-cow yield and no per-cow feed yet:

* Income. Milk sold from a herd is shared equally among the cows milked in that
  recording (revenue / cows milked), for every Normal recording of the animal's
  herd in the period. Tagged Derived.
* Costs of a herd as a whole (a feeding with no animal on it) are shared equally
  among the animals the herd holds. Tagged Derived.
* Costs recorded against THIS animal (a treatment, a vaccination dose, the calf
  milk she was given) are hers alone. Tagged Actual.
"""

import frappe
from frappe import _
from frappe.utils import flt

ACTUAL, DERIVED = "Actual", "Derived"

#: Besides anyone who can read Stock Entry: these see an animal's finances and milk
#: chart. Named, not granted Stock Entry: the endpoints compute with get_all after
#: this role gate, so the Accountant gains no ERPNext stock access.
FINANCE_ROLES = ("Livestock Accountant", "Accounts Manager", "System Manager")


def guard_finances(also="Stock Entry"):
	"""Raise unless the user may read the Animal AND (`also`, or a finance role)."""
	if not frappe.has_permission("Animal", "read"):
		frappe.throw(_("You are not permitted to read {0}.").format("Animal"), frappe.PermissionError)
	if frappe.session.user == "Administrator" or frappe.has_permission(also, "read"):
		return
	if set(frappe.get_roles()) & set(FINANCE_ROLES):
		return
	frappe.throw(_("You are not permitted to read {0}.").format(also), frappe.PermissionError)


def share(amount, parts):
	"""An equal share of `amount` between `parts`; nothing when there are none."""
	parts = int(parts or 0)
	return flt(amount) / parts if parts > 0 else 0.0


def income_lines(recordings, cows_in_herd_milked=True):
	"""One line per Normal recording: the animal's share of its revenue and kilograms.

	`recordings` need recording_date, milk_revenue, net_yield_kg and cows_milked.
	An animal that is not a milking cow (a heifer, a bull, a dry cow) is owed
	none of it."""
	if not cows_in_herd_milked:
		return []
	out = []
	for r in recordings:
		cows = int(r.get("cows_milked") or 0)
		if cows <= 0:
			continue
		out.append({
			"date": str(r["recording_date"]),
			"amount": share(r.get("milk_revenue"), cows),
			"milk_kg": share(r.get("net_yield_kg"), cows),
			"kind": DERIVED,
			"label": "Milk sold, shared by cows milked",
			"ref": r.get("name"),
		})
	return out


def event_cost(event, entry, item_rates, drug_rows, events_on_entry):
	"""What one stock-consuming event cost.

	When the event carries its own item rows (a dose, a calf's milk) the cost is
	those quantities at the issue's rate; otherwise it is the issue's whole value,
	shared between the events that point at the same issue."""
	value = flt(entry.get("total_outgoing_value"))
	priced = 0.0
	known = False
	for row in drug_rows:
		qty = flt(row.get("qty"))
		rate = flt(item_rates.get((entry["name"], row.get("item_code"))))
		if qty > 0 and rate > 0:
			priced += qty * rate
			known = True
	if known:
		return priced
	return share(value, max(events_on_entry, 1))


def cost_lines(events, entries, rates, drugs_by_event, events_per_entry, head_count, calf_milk_type):
	"""A line for each event's cost to the animal; herd-level ones shared by head count.

	`events` rows carry animal ('' for a herd-level one); the caller has already
	narrowed them to this animal's own and her herd's."""
	out = []
	for e in events:
		entry = entries.get(e["stock_entry"])
		if not entry:
			continue
		whole = event_cost(
			e, entry, rates, drugs_by_event.get(e["name"], []), events_per_entry.get(e["stock_entry"], 1)
		)
		own = bool(e.get("animal"))
		amount = whole if own else share(whole, head_count)
		if amount <= 0:
			continue
		category = (
			"Calf milk" if entry.get("stock_entry_type") == calf_milk_type
			else "Feed" if e["event_type"] == "Feeding"
			else e["event_type"]
		)
		out.append({
			"date": str(e["event_date"]), "amount": amount, "kind": ACTUAL if own else DERIVED,
			"category": category, "ref": e["name"],
			"label": f"{category}" + ("" if own else f", shared by {head_count} in the herd"),
		})
	return out


def fold(income, costs, days):
	"""Totals, per-day figures and the category breakdown."""
	per_day = {d: {"date": d, "income": 0.0, "cost": 0.0, "milk_kg": 0.0} for d in days}
	for line in income:
		if line["date"] in per_day:
			per_day[line["date"]]["income"] += line["amount"]
			per_day[line["date"]]["milk_kg"] += line["milk_kg"]
	by_category = {}
	for line in costs:
		if line["date"] in per_day:
			per_day[line["date"]]["cost"] += line["amount"]
		key = (line["category"], line["kind"])
		by_category[key] = by_category.get(key, 0.0) + line["amount"]
	total_income = sum(line["amount"] for line in income)
	total_cost = sum(line["amount"] for line in costs)
	actual = sum(line["amount"] for line in costs if line["kind"] == ACTUAL)
	n = max(len(days), 1)
	return {
		"totals": {
			"income": round(total_income, 2),
			"cost": round(total_cost, 2),
			"net": round(total_income - total_cost, 2),
			"actual_cost": round(actual, 2),
			"derived_cost": round(total_cost - actual, 2),
			"derived_income": round(total_income, 2),
			"milk_kg": round(sum(line["milk_kg"] for line in income), 2),
			"cost_per_day": round(total_cost / n, 2),
			"income_per_day": round(total_income / n, 2),
		},
		"by_day": [
			{k: (round(v, 2) if k != "date" else v) for k, v in per_day[d].items()} for d in days
		],
		"by_category": sorted(
			({"category": c, "kind": k, "amount": round(v, 2)} for (c, k), v in by_category.items()),
			key=lambda r: -r["amount"],
		),
	}
