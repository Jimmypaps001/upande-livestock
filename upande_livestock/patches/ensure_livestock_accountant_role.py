# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock Accountant role: the only one (besides System Manager) that enters insurance cover.

Desk access, the livestock desk icon and workspace, read on what the Insurance
screens show (Animal, Asset, Insurance Claim, Supplier, File, Item), and read,
write, create and submit on Upande Asset's Insurance Policy. Idempotent.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property

ROLE = "Livestock Accountant"
READ = ("Animal", "Asset", "Insurance Claim", "Supplier", "File", "Item", "Herds")
POLICY = ("Insurance Policy", ("read", "write", "create", "submit"))


def _grant(doctype, rights):
	if not frappe.db.exists("DocType", doctype):
		return
	if not (frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": ROLE, "permlevel": 0})
	        or frappe.db.exists("DocPerm", {"parent": doctype, "role": ROLE, "permlevel": 0})):
		add_permission(doctype, ROLE, 0)
	for right in rights:  # a new row starts with every other right off
		update_permission_property(doctype, ROLE, 0, right, 1)


def execute():
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1, "is_custom": 0}).insert(
			ignore_permissions=True)
	for dt in READ:
		_grant(dt, ("read",))
	_grant(*POLICY)
	for dt, name in (("Desktop Icon", "Livestock"), ("Workspace", "Livestock")):
		if frappe.db.exists(dt, name):
			doc = frappe.get_doc(dt, name)
			if not any(r.role == ROLE for r in doc.get("roles") or []):
				doc.append("roles", {"role": ROLE})
				doc.flags.ignore_permissions = True
				# A site whose icon/workspace still lists roles since deleted (Mutara: the
				# old dairy roles) must not stop the migrate; adding a row is all this does.
				doc.flags.ignore_links = True
				doc.save()
	frappe.clear_cache()
