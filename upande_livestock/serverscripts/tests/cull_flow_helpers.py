# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Shared steps for tests that walk a sale through the CEO."""

import frappe

from upande_livestock.serverscripts.culling.ceo_approve_cull import ceo_approve_cull
from upande_livestock.serverscripts.culling.send_for_ceo_approval import send_for_ceo_approval

CEO_EMAIL = "zz.ceo.test@example.com"


def ensure_ceo():
	"""A user who holds the Livestock CEO role (the proposal email needs a reader)."""
	if not frappe.db.exists("User", CEO_EMAIL):
		frappe.get_doc({"doctype": "User", "email": CEO_EMAIL, "first_name": "ZZ CEO", "send_welcome_email": 0,
		                "roles": [{"role": "Livestock CEO"}]}).insert(ignore_permissions=True)
	elif "Livestock CEO" not in frappe.get_roles(CEO_EMAIL):
		frappe.get_doc("User", CEO_EMAIL).add_roles("Livestock CEO")
	frappe.db.commit()
	return CEO_EMAIL


def through_ceo(case):
	"""Send a Draft sale to the CEO and have it approved (as Administrator, who may act as either)."""
	ensure_ceo()
	got = send_for_ceo_approval({"case": case})
	assert got.get("ok"), got
	got = ceo_approve_cull({"case": case})
	assert got.get("ok"), got
	return got
