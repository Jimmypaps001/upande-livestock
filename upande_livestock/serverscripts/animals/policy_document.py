# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Stream a policy document inline, for the desk's document viewer.

The files are private and attached to an Insurance Policy that only Accounts can
read, so the framework's own /private/files URL refuses everyone else. This hands
the file over to anyone who may read Animals, or holds a cover role.
"""

import mimetypes

import frappe
from frappe import _

from upande_livestock.serverscripts.common import insurance_cover


@frappe.whitelist()
def policy_document(file):
	insurance_cover.guard_view()
	doc = frappe.db.get_value("File", file, ["file_name", "attached_to_doctype"], as_dict=True)
	if not doc or doc.attached_to_doctype != "Insurance Policy":
		frappe.throw(_("That is not a policy document."), frappe.PermissionError)
	content = frappe.get_doc("File", file).get_content()
	if isinstance(content, str):
		content = content.encode()
	frappe.local.response.filename = doc.file_name
	frappe.local.response.filecontent = content
	frappe.local.response.type = "download"
	frappe.local.response.content_type = mimetypes.guess_type(doc.file_name)[0] or "application/octet-stream"
	frappe.local.response.display_content_as = "inline"
