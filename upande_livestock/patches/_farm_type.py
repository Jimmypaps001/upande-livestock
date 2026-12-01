# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Is this site a dairy farm? Until onboarding records a farm type, patches ask this.

FARM-TYPE: a stand-in for the farm-type flag onboarding will set. A site is a
dairy when it has recorded milk or named its milking herds. Patches that seed
beef defaults (labour rates, calf separation, natural service) use it to leave a
dairy site exactly as it was.
"""

import frappe


def is_dairy_site() -> bool:
	if frappe.db.table_exists("Milk Recording") and frappe.db.count("Milk Recording"):
		return True
	if frappe.db.table_exists("Livestock Milking Herd") and frappe.db.count(
		"Livestock Milking Herd", {"parent": "Livestock Settings"}
	):
		return True
	return False
