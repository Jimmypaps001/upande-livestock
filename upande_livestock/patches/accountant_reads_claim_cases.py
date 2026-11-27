# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock Accountant reads Livestock Disposal, so the Culling page shows her the claims.

Read only: she raises and settles the insurance claim through role-gated endpoints
(`culling.assert_claimer`), never by writing a disposal herself. Idempotent.
"""

import frappe

from upande_livestock.patches.ensure_livestock_accountant_role import ROLE, _grant


def execute():
	if not frappe.db.exists("Role", ROLE):
		return
	_grant("Livestock Disposal", ("read",))
	frappe.clear_cache()
