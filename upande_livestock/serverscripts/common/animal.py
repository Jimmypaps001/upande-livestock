# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Shared Animal helpers used by more than one entry path.

Calf creation lives here, in one function, rather than duplicated in the
Livestock Event controller and in api/operations.py: every Birth event —
whether inserted from the desk form, or created by record_birth /
record_calf_births — leaves `animal` unset and lets
LivestockEvent.create_calf_if_needed() call create_calf() here. If more than
one path created Animals independently, a birth booked through any of them
could create the calf twice.
"""

import frappe
from frappe import _
from frappe.utils import flt

from upande_livestock.serverscripts.common import animal_id
from upande_livestock.serverscripts.common.timings import read_setting


def resolve_calf_herd(sex=None):
	"""The herd a newborn calf belongs in, or None if nothing resolves.

	Sex decides this before anything else does. A heifer calf joins the growth
	ladder and climbs it; a bull calf goes to the bull herd, where a selling
	window may be running against it. Sending both to one herd — which is what
	happened before the Herd Movement settings existed — puts bull calves on a
	ladder built for animals that will one day be milked.

	Falling back through: the sex-specific herd, the old single Default Calf
	Herd, the calf-rearing flag, the age bracket, and finally the herd with the
	lowest min_age.
	"""
	from upande_livestock.serverscripts.common import herd_movement

	by_sex = herd_movement.calf_herd(sex) if sex else None
	if by_sex and frappe.db.exists("Herds", by_sex):
		return by_sex

	explicit = frappe.db.get_single_value("Livestock Settings", "default_calf_herd")
	if explicit and frappe.db.exists("Herds", explicit):
		return explicit

	flagged = frappe.db.get_value("Herds", {"custom_is_calf_rearing": 1}, "name")
	if flagged:
		return flagged

	# read_setting, not get_single_value: these are Float fields, and
	# get_single_value casts an unset Float to 0.0 — so `is not None` would always
	# be true and this branch would silently query for a herd with min_age=0,
	# max_age=0 instead of being skipped when the setting was never configured.
	min_age = read_setting("default_calf_herd_min_age")
	max_age = read_setting("default_calf_herd_max_age")
	if min_age not in (None, "") and max_age not in (None, ""):
		bracketed = frappe.db.get_value("Herds", {"min_age": flt(min_age), "max_age": flt(max_age)}, "name")
		if bracketed:
			return bracketed

	youngest = frappe.get_all("Herds", fields=["name"], order_by="min_age asc", limit=1)
	return youngest[0].name if youngest else None


# An animal with one of these statuses has left the herd. It keeps its
# `current_herd` so its history stays readable, which is precisely why every
# headcount has to exclude it explicitly.
RETIRED_STATUSES = ("Dead", "Deceased", "Sold", "Culled", "Disposed", "Transferred Out")


def live_herd_count(herd):
	"""How many animals are actually in `herd` right now.

	The count used to be every Animal row pointing at the herd, retired ones
	included — so a herd that had sold four cows still reported them, and feed
	was manufactured for animals that were no longer on the farm. A disposal
	sets the status and leaves `current_herd` alone on purpose, so the status
	filter is the only thing that can tell the difference.
	"""
	return frappe.db.count(
		"Animal",
		{
			"current_herd": herd,
			"docstatus": ["!=", 2],
			"status": ["not in", RETIRED_STATUSES],
		},
	)


def service_record(animals=None):
	"""Services and conception rate per animal, read off her Service events.

	Animal used to carry `total_services` and `conception_rate` columns that
	nothing ever wrote, so every cow read 0 and the herd median was empty. The
	events are the record; this counts them.

	The rate is over SETTLED services — confirmed, or found not pregnant or
	aborted. A service still waiting on its pregnancy check has no answer yet,
	and counting it as a miss would mark every recently served cow down. A cow with nothing settled has no rate
	(None), not a rate of zero.
	"""
	from upande_livestock.upande_livestock.doctype.livestock_event.livestock_event import (
		SERVICE_FAILED,
		SERVICE_HELD,
	)

	if animals is not None and not animals:
		return {}
	where = "AND animal IN %(animals)s" if animals else ""
	rows = frappe.db.sql(
		f"""SELECT animal,
		           COUNT(*) AS services,
		           SUM(pregnancy_confirmation_status = %(held)s) AS held,
		           SUM(pregnancy_confirmation_status IN %(failed)s) AS failed
		    FROM `tabLivestock Event`
		    WHERE event_type = 'Service' AND docstatus = 1 {where}
		    GROUP BY animal""",
		{"held": SERVICE_HELD, "failed": SERVICE_FAILED, "animals": tuple(animals or ())},
		as_dict=True,
	)
	out = {}
	for r in rows:
		settled = int(r.held or 0) + int(r.failed or 0)
		out[r.animal] = {
			"services": int(r.services),
			"held": int(r.held or 0),
			"conception_rate": round(100.0 * int(r.held or 0) / settled, 1) if settled else None,
		}
	return out


def recompute_herd_count(herd):
	"""Set Herds.number_of_animals to the live count."""
	if not herd:
		return
	if frappe.db.get_value("Herds", herd, "counting") == "By number":
		# a shoat herd's head is its ledger's, not a count of Animal records
		return
	frappe.db.set_value("Herds", herd, "number_of_animals", live_herd_count(herd))


def calf_herd_with_dam(dam_doc):
	"""A calf born to a cow in a mating group (Breeding herd) stays with her.

	Beef calves live in their mother's herd until the separation age, then move
	to the feedlot or to breeding. Any other dam's calf follows the Settings
	calf herds as before.
	"""
	herd = dam_doc.current_herd
	if herd and frappe.db.get_value("Herds", herd, "herd_class") == "Breeding":
		return herd
	return None


def create_calf(dam, tag_number, sex, event_date, birth_weight=None, burn_name=None, herd=None,
                 breed=None, health_status=None, vet_remarks=None, photo=None, sire=None, sire_link=None,
                 sire_animal=None, sire_name=None):
	"""Insert a newborn Animal and return its name.

	Throws on a duplicate tag before writing anything, so a mistyped tag cannot
	half-create a birth.

	`breed` overrides the dam's — a calf by a different sire is not necessarily
	its mother's breed. `sire` is the bull's name as the Calving carries it; blank
	stays blank, nothing is invented. The condition at birth is recorded on the animal because
	it is a fact about this animal on one day, not a health case to be followed.
	"""
	if sex not in ("Female", "Male"):
		frappe.throw(_("Calf sex must be Female or Male."))

	# The number is the farm's own register entry — A039/26 for a heifer, B013/26
	# for a bull — and the system hands it out rather than asking for it. A tag
	# that does arrive is tidied (a letter O for the leading zero, a backslash for
	# the separator) but not otherwise second-guessed: paths that carry their own
	# identifiers, including the test suite, must keep working.
	tag = animal_id.tidy(tag_number or "")
	if not tag:
		tag = animal_id.allocate(sex, event_date)
	if frappe.db.exists("Animal", tag):
		frappe.throw(_("Animal {0} already exists — pick a different calf tag.").format(tag))

	dam_doc = frappe.get_doc("Animal", dam)
	target_herd = herd or calf_herd_with_dam(dam_doc) or resolve_calf_herd(sex)
	if not target_herd:
		frappe.throw(_("No calf herd could be resolved. Set Default Calf Herd in Livestock Settings."))

	calf = frappe.new_doc("Animal")
	calf.tag_number = tag
	# The register number is the animal's name; book_number is read-only on the
	# form, so it is written here and nowhere else.
	calf.book_number = tag
	calf.burn_name = burn_name or tag
	calf.sex = sex
	calf.date_of_birth = event_date
	calf.acquisition_date = event_date
	calf.current_herd = target_herd
	calf.company = dam_doc.company or frappe.db.get_single_value(
		"Livestock Settings", "custom_default_company"
	)
	calf.dam = dam
	if sire_animal:
		# The farm's own bull; his register number is the label, as on the Service.
		calf.sire = sire_animal
		calf.sire_name = frappe.db.get_value("Animal", sire_animal, "tag_number") or sire_animal
	elif sire_name:
		calf.sire_name = sire_name
	calf.birth_weight_kg = flt(birth_weight)
	calf.origin = "Born on Farm"
	calf.status = "Active"
	calf.repro_status = "Calf"
	calf.breed = breed or dam_doc.breed
	if dam_doc.species:
		calf.species = dam_doc.species
	if health_status:
		calf.birth_health_status = health_status
	if vet_remarks:
		calf.birth_vet_remarks = vet_remarks
	if photo:
		calf.image = photo
	if (sire or "").strip():
		calf.sire_name = sire.strip()
	if sire_link:
		calf.sire_link = sire_link
	calf.insert(ignore_permissions=True)

	recompute_herd_count(target_herd)
	# On the fixed-asset register like the rest of the herd; never fails the birth.
	from upande_livestock.serverscripts.common.calf_asset import create_calf_asset

	create_calf_asset(calf)
	return calf.name


def create_bought_animal(tag, sex, arrived, burn_name=None, breed=None,
                         date_of_birth=None, seller_tag=None, origin="Purchased"):
	"""Insert an Animal that arrived bought rather than born.

	HERE RATHER THAN IN THE ENDPOINT, beside `create_calf`, because Animal
	creation is the thing this module exists to be the only place for — see
	test_livestock_event.test_only_one_place_creates_a_calf_animal, which was
	written after two paths for creating a calf drifted apart. A bought animal
	is not a calf, but it is an Animal, and the next person to need a third way
	in should find all of them in one file.

	NO HERD IS SET. A calf is born into one, which is why `create_calf` places
	her; a bought animal arrives, and arriving is a Movement — that is what
	gives her a first line in her own history saying where she came from. The
	caller moves her.

	`origin` is what separates the two on every report that asks where the
	farm's animals came from — and separates a purchase from a gift, which the
	field's own vocabulary already distinguishes ("Transferred In"). An animal
	nobody paid for is not a purchase however she arrived.
	"""
	if sex not in ("Female", "Male"):
		frappe.throw(_("An animal is Female or Male."))
	if frappe.db.exists("Animal", tag):
		frappe.throw(_("Animal {0} already exists.").format(tag))

	doc = frappe.new_doc("Animal")
	doc.tag_number = tag
	doc.burn_name = burn_name or tag
	doc.sex = sex
	doc.status = "Active"
	doc.date_of_birth = date_of_birth or None
	doc.acquisition_date = arrived
	doc.breed = breed or None
	doc.origin = origin
	doc.company = frappe.db.get_single_value("Livestock Settings", "custom_default_company")
	if seller_tag and doc.meta.has_field("book_number"):
		# Her tag at the farm she came from. Kept because a dispute about which
		# animal was sold is settled by the seller's number, not by ours.
		doc.book_number = seller_tag
	doc.insert(ignore_permissions=True)
	return doc.name


STATUS_BY_DISPOSAL_TYPE = {
	"Sold": "Sold",
	# A gift leaves the farm with no sale behind it. "Transferred Out" is the
	# one status that says exactly that; Sold would invent revenue and Culled
	# would say the animal was destroyed.
	"Gifted": "Transferred Out",
	"Culled (Farm Use)": "Culled",
	"Died — Natural Causes": "Dead",
	"Died — Disease": "Dead",
	"Died — Accident": "Dead",
	"Condemned": "Culled",
	"Slaughtered": "Culled",
	# Gone from the farm, not destroyed: like a gift, with no sale behind it.
	"Stolen": "Transferred Out",
}


def retire_animal(animal, disposal_type):
	"""Set the animal's final status and disable it. History is left intact."""
	status = STATUS_BY_DISPOSAL_TYPE.get(disposal_type, "Culled")
	herd = frappe.db.get_value("Animal", animal, "current_herd")
	frappe.db.set_value("Animal", animal, {"status": status, "disabled": 1}, update_modified=False)
	recompute_herd_count(herd)


# NOTE: there is deliberately no custom link query here. Frappe's default link
# search already excludes a record whose `disabled` Check field is set —
# frappe/desk/search.py:215-217:
#
#     if meta.get("fields", {"fieldname": "disabled", "fieldtype": "Check"}):
#         filters.append([doctype, "disabled", "!=", 1])
#
# so naming the field `disabled` is the whole implementation. A hand-rolled
# standard_queries function would have to re-implement user-permission
# enforcement, search_fields, title-field matching and as_dict handling, and
# would silently lose them — a permissions regression dressed up as a feature.
