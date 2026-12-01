# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""One animal's family: her dam and sire, and every calf she or he left.

The phone keeps only the animals still on the farm, so a calf that was sold or
died is missing from its own table; this asks the record. Offspring are the
animals whose `dam` is her, or whose `sire` (the Animal link) is him, or —
for calves registered with only a sire's name written in (Kaitet's A.I. and
older records) — whose `sire_name` is his id or burn name. Any parent field a
site lacks is simply skipped. Disposed calves come back too, with their status,
so the phone can grey them rather than lose them.

A male also gets his record as a sire, from the Service events that name him
(`sire_animal`, the farm's own bull on a natural service, or `sire`, the text
naming his id or burn name): how many distinct females he has served, how many
services, the last one, and — where the pregnancy checks name him too — his
conception rate. What is not known is null, never zero. `breedingBull` says
whether he is kept for breeding (stream, herd, or a sire on record).

Read-guarded on Animal.
"""

import frappe

from upande_livestock.serverscripts.common import animal_stage, thumbs
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run

FIELDS = ["name", "burn_name", "tag_number", "sex", "date_of_birth", "status", "disabled",
          "image", "current_herd"]


@frappe.whitelist()
def animal_family(payload=None):
	"""{parents: {dam, sire}, offspring: [...], sons, daughters, bred} for one animal."""

	def go():
		guard_read("Animal")
		d = as_dict(payload)
		name = (d.get("animal") or "").strip()
		if not name:
			frappe.throw(frappe._("Select an animal."))
		cols = [c for c in ("name", "burn_name", "sex", "dam", "sire", "sire_name", "sire_link", "stream", "current_herd")
		        if c == "name" or _has("Animal", c)]
		a = frappe.db.get_value("Animal", name, cols, as_dict=True)
		if not a:
			frappe.throw(frappe._("{0} is not an animal on this farm.").format(name))
		return {"ok": True, "id": a.name, **family(a)}

	return run(go, "livestock animal_family failed")


def _has(doctype, fieldname):
	return bool(frappe.get_meta(doctype).has_field(fieldname))


def family(a):
	a = frappe._dict(a)
	offspring = [_card(r) for r in _offspring(a)]
	bred = sire_record(a) if a.get("sex") == "Male" else None
	return {
		"parents": {"dam": _parent(a.get("dam")),
		            "sire": _parent(a.get("sire")) or _named_sire(a.get("sire_name"))
		            or _named_sire(_ai_sire_label(a.get("sire_link")))},
		"offspring": offspring,
		"sons": sum(1 for o in offspring if o["sex"] == "Male"),
		"daughters": sum(1 for o in offspring if o["sex"] == "Female"),
		"bred": bred,
		"breedingBull": is_breeding_male(a, bred, offspring),
	}


def is_breeding_male(a, bred, offspring):
	"""A male kept for breeding: the Breeding stream, a Breeding-class herd, or a
	sire on record (a service names him, or a calf does)."""
	if a.get("sex") != "Male":
		return False
	if animal_stage.is_breeding_bull(a) or (bred and bred["services"]) or offspring:
		return True
	return bool(a.get("current_herd")) and frappe.db.get_value("Herds", a.current_herd, "herd_class") == "Breeding"


def sire_record(a):
	"""His services as a sire: distinct females, services, last service, conception rate.

	A service names its bull either as the farm's own animal (`sire_animal`, a
	natural service) or as text in `sire` (his id or burn name; Kaitet's records).
	Both are counted, whichever columns the site has; neither present: no record."""
	a = frappe._dict(a) if not isinstance(a, str) else frappe._dict(name=a)
	names = tuple({x for x in (a.name, a.get("burn_name")) if x})
	where, params = [], {"name": a.name, "names": names}
	if _has("Livestock Event", "sire_animal"):
		where.append("sire_animal = %(name)s")
	if _has("Livestock Event", "sire"):
		where.append("sire in %(names)s")
	if not where:
		return None
	named = "(" + " or ".join(where) + ")"
	row = frappe.db.sql(
		f"""select count(*) as services, count(distinct animal) as cows, max(event_date) as last
		from `tabLivestock Event`
		where docstatus = 1 and event_type = 'Service' and {named}""", params, as_dict=True)[0]
	services = row.services or 0
	conceptions = frappe.db.sql(
		f"""select count(*) from `tabLivestock Event`
		where docstatus = 1 and event_type = 'Pregnancy Diagnosis'
		  and diagnosis_result = 'Confirmed' and {named}""", params)[0][0] or 0
	return {
		"cows": row.cows or 0,
		"services": services,
		"lastService": str(row.last) if row.last else None,
		"conceptions": conceptions,
		# Null, not zero: a bull with no service on record has no rate.
		"conceptionRate": min(100, round(conceptions * 100.0 / services)) if services else None,
	}


def _offspring(a):
	names = [x for x in {a.name, a.get("burn_name")} if x]
	sex = a.get("sex")
	by_dam = {"dam": a.name} if _has("Animal", "dam") else None
	by_sire = {}
	if _has("Animal", "sire"):
		by_sire["sire"] = a.name
	if _has("Animal", "sire_name"):
		by_sire["sire_name"] = ["in", names]
	or_filters = {}
	if sex == "Female":
		or_filters = by_dam or {}
	elif sex == "Male":
		or_filters = by_sire
	else:
		or_filters = {**(by_dam or {}), **by_sire}
	if not or_filters:
		return []
	rows = frappe.get_all("Animal", or_filters=or_filters, fields=FIELDS,
	                      order_by="date_of_birth desc, name asc", limit_page_length=0)
	return [r for r in rows if r.name != a.name]


def _parent(name):
	if not name:
		return None
	r = frappe.db.get_value("Animal", name, FIELDS, as_dict=True)
	return _card(r) if r else {"id": name, "name": name, "tag": None, "sex": None, "dob": None,
	                            "status": None, "active": False, "photo": None, "thumb": None,
	                            "onRecord": False}


def _ai_sire_label(sire_link):
	"""The A.I. sire's label (Livestock Sire, Kaitet), or None."""
	if not sire_link:
		return None
	from upande_livestock.serverscripts.common.livestock_sire import label_of

	return label_of(sire_link) or sire_link


def _named_sire(text):
	"""A sire written in by name only (A.I. bull, or a bull not on the farm)."""
	if not text:
		return None
	match = frappe.db.get_value("Animal", {"burn_name": text}, "name") or (
		text if frappe.db.exists("Animal", text) else None)
	if match:
		return _parent(match)
	return {"id": None, "name": text, "tag": None, "sex": "Male", "dob": None, "status": None,
	        "active": False, "photo": None, "thumb": None, "onRecord": False}


def _card(r):
	active = not r.disabled and r.status not in animal_stage.RETIRED
	return {
		"id": r.name,
		"name": r.burn_name or r.name,
		"tag": r.tag_number,
		"sex": r.sex,
		"dob": str(r.date_of_birth) if r.date_of_birth else None,
		"status": r.status or ("Disabled" if r.disabled else None),
		"active": bool(active),
		"herd": r.current_herd,
		"photo": r.image,
		"thumb": thumbs.existing_thumb(r.image) if r.image else None,
		"onRecord": True,
	}
