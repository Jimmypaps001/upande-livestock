# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock CEO role: approves animals for culling and signs disposal forms.

The role is also created by the permission rows the doctypes ship (read on every
livestock doctype, read and write on Livestock Disposal); this makes it exist on
a site that has not synced them yet, and gives it read on the ERPNext doctypes
the desk app reads (Item, BOM, Work Order) so "everything visible" holds for the
CEO as it does for a manager. Read only: nothing here lets the CEO create or
change feed, stock or items. Idempotent.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property

ROLE = "Livestock CEO"
READ_ONLY_ON = ("Item", "BOM", "Work Order")


def execute():
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1, "is_custom": 0}).insert(
			ignore_permissions=True
		)

	for doctype in READ_ONLY_ON:
		if not frappe.db.exists("DocType", doctype):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": ROLE, "permlevel": 0}) or \
				frappe.db.exists("DocPerm", {"parent": doctype, "role": ROLE, "permlevel": 0}):
			continue
		add_permission(doctype, ROLE, 0)
		update_permission_property(doctype, ROLE, 0, "read", 1)
		for right in ("write", "create", "delete", "submit", "cancel", "amend"):
			update_permission_property(doctype, ROLE, 0, right, 0)

	frappe.clear_cache()
