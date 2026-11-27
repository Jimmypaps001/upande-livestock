"""Antibiotic and colostrum milk: the same milk, tagged and kept apart.

There is ONE milk item. What a milking is for is carried as a tag, not as a
different item:

* the Milk Recording's `milk_purpose` (Normal / Antibiotic / Colostrum),
* the Stock Entry it posts: a `custom_milk_tag` ("Antibiotic milking",
  "Colostrum milking"; "Normal" otherwise), a link back to the recording (which
  holds the list of cows) and a named Stock Entry Type ("Milking - Antibiotic",
  "Milking - Colostrum"), so the ledger can be filtered either way,
* the WAREHOUSE: each tag is received into its own store (Livestock Settings),
  so the milk cannot be mixed with the saleable tank. Everything that sells or
  delivers milk reads the milk store and the Normal recordings only.

Calves are fed from the colostrum store (`feeding.feed_calf_milk`): a Material
Issue of the milk item out of it, of the "Calf Milk Feeding" type. Antibiotic
milk goes into stock and no further for now.

`ensure_setup` makes what is missing (the two stores, the stock entry types) and
fills the settings only where empty, so a farm that chose its own keeps them.
Safe to run any number of times.
"""

import frappe

PURPOSES = ("Normal", "Antibiotic", "Colostrum")
NORMAL, ANTIBIOTIC, COLOSTRUM = PURPOSES
CALF_MILK_TYPE = "Calf Milk Feeding"
TAGS = {NORMAL: "Normal", ANTIBIOTIC: "Antibiotic milking", COLOSTRUM: "Colostrum milking"}
ENTRY_TYPES = {ANTIBIOTIC: "Milking - Antibiotic", COLOSTRUM: "Milking - Colostrum"}
STORES = {ANTIBIOTIC: ("custom_antibiotic_milk_warehouse", "Antibiotic Milk Store"),
          COLOSTRUM: ("custom_colostrum_warehouse", "Colostrum Store")}


def purpose_of(doc_or_value):
	"""A recording's purpose; recordings made before the field existed are Normal."""
	value = doc_or_value if isinstance(doc_or_value, str) or doc_or_value is None else doc_or_value.get("milk_purpose")
	return value if value in PURPOSES else NORMAL


def milk_item():
	return frappe.db.get_single_value("Livestock Settings", "custom_milk_item")


def store_for(purpose):
	"""The store a purpose's milk is received into (None for Normal: the milk store)."""
	field = STORES.get(purpose)
	return frappe.db.get_single_value("Livestock Settings", field[0]) if field else None


def warehouse():
	return store_for(COLOSTRUM)


def ensure_entry_type(name, purpose="Material Receipt"):
	if frappe.db.exists("Stock Entry Type", name):
		return name
	doc = frappe.new_doc("Stock Entry Type")
	doc.name = name
	if doc.meta.has_field("stock_entry_type_name"):
		doc.stock_entry_type_name = name
	doc.purpose = purpose
	doc.is_standard = 0
	doc.insert(ignore_permissions=True)
	return name


def ensure_stock_entry_type():
	"""The Material Issue type calf milk is booked under."""
	return ensure_entry_type(CALF_MILK_TYPE, "Material Issue")


def _company():
	return (
		frappe.db.get_single_value("Livestock Settings", "custom_default_company")
		or frappe.defaults.get_global_default("company")
	)


def ensure_setup(company=None):
	"""Make the stores and stock entry types if missing; return what is set."""
	ensure_stock_entry_type()
	for name in ENTRY_TYPES.values():
		ensure_entry_type(name)
	company = company or _company()
	out = {}
	for purpose, (field, label) in STORES.items():
		chosen = frappe.db.get_single_value("Livestock Settings", field)
		if not chosen or not frappe.db.exists("Warehouse", chosen):
			chosen = None
			if company:
				abbr = frappe.db.get_value("Company", company, "abbr")
				name = f"{label} - {abbr}"
				if frappe.db.exists("Warehouse", name):
					chosen = name
				else:
					doc = frappe.new_doc("Warehouse")
					doc.warehouse_name = label
					doc.company = company
					# Beside the milk store: same parent and, where the site makes
					# one mandatory, the same farm.
					template = frappe.db.get_single_value("Livestock Settings", "custom_milk_target_warehouse")
					if template:
						for f in ("parent_warehouse", "custom_farm"):
							if doc.meta.has_field(f):
								doc.set(f, frappe.db.get_value("Warehouse", template, f))
					doc.insert(ignore_permissions=True)
					chosen = doc.name
			if chosen and not frappe.db.get_single_value("Livestock Settings", field):
				frappe.db.set_single_value("Livestock Settings", field, chosen)
		out[purpose] = chosen
	return out
