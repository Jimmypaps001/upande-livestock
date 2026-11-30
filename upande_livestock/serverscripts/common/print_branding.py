# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The name, logo and address a printed form carries.

One function every print format can call from Jinja (it is registered in
hooks.py `jinja`):

	{% set b = get_print_branding(doc.company) %}
	{{ b.name }} {{ b.logo }} {{ b.address_lines }} {{ b.phone }} {{ b.email }}
	{{ b.letter_head_html }} {{ b.footer }}

Livestock Settings > Print & branding wins; anything left blank falls back to
the Company (name, logo, and its default address), so a farm that never opens
that tab still prints a sensible header. Read with get_single_value, not through
a permission check: a print runs as whoever prints it and the header is not a
secret.
"""

import frappe

FIELDS = (
	"branding_name", "branding_logo", "branding_phone", "branding_email",
	"branding_address", "branding_letter_head", "branding_footer",
)


def _company_address(company):
	"""The Company's primary/default address as printable lines, or []."""
	if not company:
		return []
	try:
		rows = frappe.db.sql(
			"""SELECT a.address_line1, a.address_line2, a.city, a.pincode, a.country
			   FROM `tabAddress` a JOIN `tabDynamic Link` l ON l.parent = a.name
			   WHERE l.link_doctype = 'Company' AND l.link_name = %s AND a.disabled = 0
			   ORDER BY a.is_primary_address DESC, a.modified DESC LIMIT 1""",
			company, as_dict=True,
		)
	except Exception:
		return []
	if not rows:
		return []
	r = rows[0]
	town = " ".join(x for x in (r.pincode, r.city) if x)
	return [x for x in (r.address_line1, r.address_line2, town, r.country) if x]


def get_print_branding(company=None):
	"""The header details for a printed form, with the Company as the fallback."""
	company = company or frappe.db.get_single_value("Livestock Settings", "custom_default_company")
	s = {f: (frappe.db.get_single_value("Livestock Settings", f) or "") for f in FIELDS}
	c = frappe.db.get_value("Company", company, ["company_name", "company_logo", "phone_no", "email"], as_dict=True) \
		if company and frappe.db.exists("Company", company) else None
	c = c or frappe._dict()

	lines = [x.strip() for x in s["branding_address"].splitlines() if x.strip()] or _company_address(company)
	head = s["branding_letter_head"]
	return frappe._dict(
		name=s["branding_name"] or c.get("company_name") or company or "",
		logo=s["branding_logo"] or c.get("company_logo") or "",
		address_lines=lines,
		phone=s["branding_phone"] or c.get("phone_no") or "",
		email=s["branding_email"] or c.get("email") or "",
		footer=s["branding_footer"],
		letter_head=head or "",
		letter_head_html=(frappe.db.get_value("Letter Head", head, "content") or "") if head else "",
	)
