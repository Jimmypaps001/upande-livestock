"""Drop a letter head that no longer exists before a document is validated.

A company's default letter head is copied onto every new invoice, payment,
delivery note and journal. When that Letter Head is deleted (the farm is
clearing old ones), every save then fails with "Could not find Letter Head:
…". A letter head only decides how a print looks, so a dangling one is
cleared and the document saves; the print falls back to the default.
"""

import frappe


def _letter_head_fields(doctype):
	return [
		df.fieldname
		for df in frappe.get_meta(doctype).get("fields", {"fieldtype": "Link", "options": "Letter Head"})
	]


def clear_missing_letter_head(doc, method=None):
	for fieldname in _letter_head_fields(doc.doctype):
		name = doc.get(fieldname)
		if name and not frappe.db.exists("Letter Head", name):
			doc.set(fieldname, None)
