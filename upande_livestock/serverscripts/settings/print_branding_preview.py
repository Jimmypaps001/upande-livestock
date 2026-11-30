# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Where to look at the Disposal Approval Form with the farm's branding on it.

Returns the print-view URL of the latest Delivery Note that carries a disposal
form; with none yet, a sample render of the same print format on an empty
Delivery Note. Only whoever is shown the Print & branding tab may ask.
"""

from urllib.parse import quote

import frappe
from frappe import _

from upande_livestock.serverscripts.common.envelope import run
from upande_livestock.serverscripts.settings._shared import may_see_branding

PRINT_FORMAT = "Disposal Approval Form"


@frappe.whitelist()
def print_branding_preview():
	def go():
		if not may_see_branding():
			frappe.throw(_("You are not permitted to see the print branding."), frappe.PermissionError)
		name = frappe.db.get_value(
			"Delivery Note",
			{"custom_livestock_disposal": ["is", "set"], "docstatus": ["<", 2]},
			"name", order_by="creation desc",
		)
		if name:
			url = (f"/printview?doctype=Delivery%20Note&name={quote(name)}"
			       f"&format={quote(PRINT_FORMAT)}&no_letterhead=1")
			return {"ok": True, "delivery_note": name, "url": url, "html": None}
		doc = frappe.new_doc("Delivery Note")
		doc.name = _("Sample")
		doc.company = frappe.db.get_single_value("Livestock Settings", "custom_default_company")
		html = frappe.get_print("Delivery Note", doc=doc, print_format=PRINT_FORMAT, no_letterhead=1)
		return {"ok": True, "delivery_note": None, "url": None, "html": html}

	return run(go, "livestock print_branding_preview failed")
