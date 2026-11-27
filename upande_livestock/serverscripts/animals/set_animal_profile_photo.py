# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""set_animal_profile_photo: make one of her gallery pictures her profile photo."""

import frappe
from frappe import _

from upande_livestock.serverscripts.common.envelope import LIVESTOCK_ROLES, as_dict, run
from upande_livestock.serverscripts.common.guards import require_employee


@frappe.whitelist()
def set_animal_profile_photo(animal=None, file=None, payload=None):
	"""Her profile photo becomes the picture `file` (a File of hers). The old one stays in her gallery."""
	from upande_livestock.serverscripts.animals.animal_photos import _attach, _check_animal, _keep_old_profile, _owned_file

	def go():
		d = as_dict(payload) if payload else {}
		a = (animal or d.get("animal") or "").strip()
		fn = file or d.get("file")
		require_employee("Animal")
		_check_animal(a)
		if not (frappe.has_permission("Animal", "write", a) or set(frappe.get_roles()) & set(LIVESTOCK_ROLES)):
			frappe.throw(_("You are not permitted to change {0}.").format(a), frappe.PermissionError)
		row = _owned_file(a, fn)
		_keep_old_profile(a)
		if not (row.attached_to_doctype == "Animal"):
			_attach(row.file_url, "Animal", a)
		frappe.db.set_value("Animal", a, "image", row.file_url)
		return {"ok": True, "animal": a, "url": row.file_url}

	return run(go, "livestock set_animal_profile_photo failed")
