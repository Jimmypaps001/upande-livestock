# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The colostrum and antibiotic milk stores, their stock entry types and the Calf
Milk Feeding type, with the Livestock Settings that point at them (only where unset)."""

import frappe


def execute():
	if not (frappe.db.table_exists("Stock Entry Type") and frappe.db.table_exists("Item")):
		return
	from upande_livestock.serverscripts.common import colostrum

	try:
		colostrum.ensure_setup()
	except Exception:
		# A site with no company yet has nothing to attach a store to; the feeding
		# and milking endpoints say what is missing when first used.
		frappe.log_error(title="seed_colostrum_setup")
