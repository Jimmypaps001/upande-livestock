# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Open sale cases go back to the CEO.

A sale used to run raised -> vet -> manager -> posted. It now starts with the
Livestock CEO (see common/culling.SALE_CHAIN). A sale still open when this
runs has no CEO approval, so it is put back at "Awaiting CEO"; the vet's
verdict, if it already has one, is kept and the case skips the vet again once
the CEO has approved. Posted and refused cases are untouched. Idempotent.
"""

import frappe


def execute():
	if not frappe.db.has_column("Livestock Disposal", "custom_review_status"):
		return
	frappe.db.sql(
		"""UPDATE `tabLivestock Disposal`
		   SET custom_review_status = 'Awaiting CEO'
		   WHERE docstatus = 0 AND custom_cull_flow = 'Sale'
		     AND custom_review_status IN ('Draft', 'Awaiting Vet', 'Awaiting Approval', 'Approved')
		     AND IFNULL(custom_ceo_approved_on, '') = ''"""
	)
