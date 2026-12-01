"""The herd a test files its cow in.

Kaitet's tests name "Lactating group 1" (a milking herd on the dairy site); a beef
site (Mutara) has no herd of that name. Use it where it exists, else the beef
"Breeding Cows", else the first Breeding-class herd, so the tests run on either farm."""

import frappe

KAITET_HERD = "Lactating group 1"
BEEF_HERD = "Breeding Cows"


def cow_herd():
	for name in (KAITET_HERD, BEEF_HERD):
		if frappe.db.exists("Herds", name):
			return name
	return (
		frappe.db.get_value("Herds", {"herd_class": "Breeding"}, "name", order_by="name asc")
		or frappe.db.get_value("Herds", {}, "name", order_by="name asc")
	)
