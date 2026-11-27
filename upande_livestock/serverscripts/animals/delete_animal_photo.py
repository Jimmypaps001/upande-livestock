# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""delete_animal_photo: the Livestock Manager takes a picture out of her gallery."""

import os

import frappe
from frappe import _

from upande_livestock.serverscripts.common.envelope import as_dict, run

DELETE_ROLES = ("Livestock Manager", "System Manager")


@frappe.whitelist()
def delete_animal_photo(animal=None, file=None, payload=None):
	"""Delete one of her pictures. Manager only; her current profile photo must be changed first."""
	from upande_livestock.serverscripts.animals.animal_photos import _check_animal, _owned_file
	from upande_livestock.serverscripts.common import thumbs

	def go():
		d = as_dict(payload) if payload else {}
		a = (animal or d.get("animal") or "").strip()
		fn = file or d.get("file")
		if not (frappe.session.user == "Administrator" or set(frappe.get_roles()) & set(DELETE_ROLES)):
			frappe.throw(_("Only a Livestock Manager can delete a photo."), frappe.PermissionError)
		_check_animal(a)
		row = _owned_file(a, fn)
		if row.file_url == frappe.db.get_value("Animal", a, "image"):
			frappe.throw(_("This is {0}'s profile photo. Choose another profile photo first.").format(a))
		others = frappe.db.count("File", {"file_url": row.file_url, "name": ["!=", row.name]})
		frappe.delete_doc("File", row.name, ignore_permissions=True, force=True)
		if not others:
			t = thumbs.thumb_url_for(row.file_url)
			if t and os.path.exists(thumbs._path(t)):
				os.remove(thumbs._path(t))
		return {"ok": True, "animal": a, "file": row.name}

	return run(go, "livestock delete_animal_photo failed")
