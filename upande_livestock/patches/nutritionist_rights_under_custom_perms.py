# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Give the Livestock Nutritionist its schema rights where Custom DocPerms hide them.

Once a doctype has any Custom DocPerm, Frappe reads only those and ignores the
doctype's own permissions. Kaitet's role patches (the Livestock Accountant's
Herds read) copied Herds' permissions into Custom DocPerms before the merge
brought the Nutritionist into herds.json, so on such a site the role's Herds
read never takes effect and the Ration Editor cannot list a herd.

For each app doctype whose schema grants the role something, and which already
has Custom DocPerms but none for the role, the schema's row is copied in.
Idempotent; a fresh site (no Custom DocPerms yet, or copied after the merge)
is left as it is.
"""

import frappe

ROLE = "Livestock Nutritionist"
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend", "report", "export",
          "print", "email", "share", "select", "if_owner")


def execute():
	if not frappe.db.exists("Role", ROLE):
		return
	rows = frappe.get_all("DocPerm", filters={"role": ROLE}, fields=["parent", "permlevel", *RIGHTS])
	for row in rows:
		if not frappe.db.exists("Custom DocPerm", {"parent": row.parent}):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": row.parent, "role": ROLE, "permlevel": row.permlevel}):
			continue
		frappe.get_doc({
			"doctype": "Custom DocPerm", "parent": row.parent, "parenttype": "DocType",
			"parentfield": "permissions", "role": ROLE, "permlevel": row.permlevel,
			**{r: row.get(r) or 0 for r in RIGHTS},
		}).insert(ignore_permissions=True)
		frappe.clear_cache(doctype=row.parent)
	frappe.db.commit()
