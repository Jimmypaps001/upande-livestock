"""What the Feed milk screen offers: the milk in stock and the calves to feed.

Colostrum (the milk item held in the colostrum store) with what the store holds today; the young calves to pick from, with their herd, age and last
weight; and a suggested quantity per calf from the body-weight percentages in
Livestock Settings. Read-guarded on Animal, the list it returns.
"""

import frappe
from frappe.utils import cint, date_diff, flt, getdate, today
from erpnext.stock.utils import get_stock_balance

from upande_livestock.serverscripts.common import colostrum, herd_movement
from upande_livestock.serverscripts.common.choices import RETIRED_STATUSES, animal_label, herd_label_map
from upande_livestock.serverscripts.common.envelope import guard_read, run

# A calf is a calf by herd (the calf groups) or, for one not yet moved, by age.
YOUNG_DAYS = 120
MAX_CALVES = 2000
COLOSTRUM = "Colostrum"
SETTINGS_PCT = {COLOSTRUM: "custom_colostrum_days2to5_pct_of_body_weight"}


def stock_kinds():
	"""What can be fed: colostrum only, the milk item held in the colostrum store."""
	item, warehouse = colostrum.milk_item(), colostrum.warehouse()
	if not (item and warehouse):
		colostrum.ensure_setup()
		item, warehouse = colostrum.milk_item(), colostrum.warehouse()
	if not (item and warehouse):
		return [{"key": COLOSTRUM, "item": item, "warehouse": warehouse, "stock_kg": 0, "ready": False}]
	return [{
		"key": COLOSTRUM, "item": item, "warehouse": warehouse, "ready": True,
		"stock_kg": round(flt(get_stock_balance(item, warehouse, today())), 2),
		"uom": frappe.db.get_value("Item", item, "stock_uom"),
	}]


def calf_rows():
	"""Young calves still on the farm, with age and the last weight."""
	herds = set(herd_movement.calf_group_herds())
	for field in ("default_calf_herd", "female_calf_herd", "male_calf_herd"):
		value = frappe.db.get_single_value("Livestock Settings", field)
		if value:
			herds.add(value)
	youngest = frappe.utils.add_days(getdate(today()), -YOUNG_DAYS)
	conditions = ["current_herd in %(herds)s"] if herds else []
	conditions.append("date_of_birth >= %(youngest)s")
	rows = frappe.db.sql(
		f"""SELECT name, tag_number, burn_name, current_herd, sex, date_of_birth, last_weight_kg
		    FROM `tabAnimal`
		    WHERE disabled = 0 AND status NOT IN %(retired)s AND ({" OR ".join(conditions)})
		    ORDER BY current_herd, tag_number
		    LIMIT {MAX_CALVES}""",
		{"herds": tuple(herds) or ("",), "youngest": youngest, "retired": tuple(RETIRED_STATUSES)},
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def feed_milk_options():
	def go():
		guard_read("Animal")
		labels = herd_label_map()
		settings = frappe.get_cached_doc("Livestock Settings")
		pct = {k: flt(settings.get(f)) for k, f in SETTINGS_PCT.items()}
		calves = []
		for r in calf_rows():
			age = date_diff(today(), r.date_of_birth) if r.date_of_birth else None
			weight = flt(r.last_weight_kg) or None
			calves.append({
				"id": r.name, "label": animal_label(r), "name": r.burn_name or "",
				"herd": r.current_herd, "herd_label": labels.get(r.current_herd or "", r.current_herd or ""),
				"sex": r.sex, "age_days": age, "weight_kg": weight,
				"suggested_kg": {
					k: round(weight * p / 100, 2) for k, p in pct.items() if weight and p
				},
			})
		herds = sorted({(c["herd"], c["herd_label"]) for c in calves if c["herd"]}, key=lambda h: h[1])
		return {
			"ok": True,
			"kinds": stock_kinds(),
			"calves": calves,
			"herds": [{"name": n, "label": label} for n, label in herds],
		}

	return run(go, "livestock feed_milk_options failed")
