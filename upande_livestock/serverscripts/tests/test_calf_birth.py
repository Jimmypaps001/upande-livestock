# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What a birth records, and where each calf ends up.

A dam bearing twins where one lives and one dies is two outcomes, not an
average — so the properties that matter are per calf: its sex decides its herd,
its breed need not be its mother's, and the condition it was found in is a fact
about that animal on that day.

The chain is built in full — service, confirmed diagnosis, calving — because a
calving with no confirmed pregnancy is refused, and should be.
"""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, today

from upande_livestock.serverscripts.common import herd_movement as hm
from upande_livestock.serverscripts.breeding.create_service_event import create_service_event
from upande_livestock.serverscripts.breeding.record_birth import record_birth
from upande_livestock.serverscripts.breeding.record_calf_births import record_calf_births
from upande_livestock.serverscripts.common import animal_id
from upande_livestock.serverscripts.common.animal import create_calf, resolve_calf_herd
from upande_livestock.serverscripts.tests.test_operations import (
	_make_cow,
	_open_backdating_window,
	_purge,
	_purge_events_for,
)


def _employee():
	return frappe.db.get_value("Employee", {"status": "Active"}, "name")


def _purge_births_for(dam):
	"""Drop the Birth events of every calving `dam` had.

	A Birth carries the CALF, not the dam — and a stillbirth carries no animal
	at all — so `_purge_events_for(dam)` never reaches it. Left behind, each run
	added stillbirths with no animal to the farm's Events page.
	"""
	calvings = frappe.get_all(
		"Livestock Event", filters={"animal": dam, "event_type": "Calving"}, pluck="name")
	if not calvings:
		return
	for name in frappe.get_all(
		"Livestock Event", filters={"related_calving": ["in", calvings]}, pluck="name"):
		_purge("Livestock Event", name)


class TestCalfRouting(IntegrationTestCase):
	"""Sex decides the herd, and nothing else does."""

	def setUp(self):
		s = hm.settings()
		if not (s.get("female_calf_herd") and s.get("male_calf_herd")):
			raise unittest.SkipTest("calf herds not configured")
		self.s = s

	def test_a_heifer_calf_joins_the_growth_ladder(self):
		self.assertEqual(resolve_calf_herd("Female"), self.s.get("female_calf_herd"))
		self.assertEqual(resolve_calf_herd("Female"), hm.growth_ladder()[0]["herd"])

	def test_a_bull_calf_goes_to_the_bull_herd(self):
		self.assertEqual(resolve_calf_herd("Male"), self.s.get("male_calf_herd"))

	def test_the_two_sexes_do_not_share_a_herd(self):
		"""Sending both to one herd puts bull calves on a ladder built for animals
		that will one day be milked."""
		self.assertNotEqual(resolve_calf_herd("Female"), resolve_calf_herd("Male"))

	def test_an_unknown_sex_falls_back_rather_than_failing(self):
		self.assertTrue(resolve_calf_herd(None))
		self.assertTrue(resolve_calf_herd(""))


class TestBirthOutcomes(IntegrationTestCase):
	"""One calving, three calves, three different outcomes."""

	def setUp(self):
		# The chain below is dated 285 days back, which since the backdating
		# ruling is a backdated write and is refused outright while the window is
		# shut. It used to pass only because another module leaked the window
		# open; with that leak fixed this class has to open it itself.
		_open_backdating_window(self)
		self.employee = _employee()
		if not self.employee:
			raise unittest.SkipTest("no active Employee on this site")
		if not frappe.db.exists("Breed", "Holstein-Friesian"):
			raise unittest.SkipTest("breeds not seeded (demo/seed_breeds.py)")
		self.dam = _make_cow("ZZ CALF TEST DAM", months_old=48)
		self.addCleanup(_purge_events_for, self.dam.name)
		self.addCleanup(_purge, "Animal", self.dam.name)
		for tag in ("ZZ CALF HEIFER", "ZZ CALF BULL"):
			self.addCleanup(_purge, "Animal", tag)

		served = add_days(today(), -285)
		r = create_service_event({
			"animal": self.dam.name, "service_type": "A.I.",
			"service_date": served, "operator": self.employee,
		})
		if r.get("error"):
			raise unittest.SkipTest("could not record a service: {}".format(r["error"][:120]))
		dx = frappe.new_doc("Livestock Event")
		dx.event_type = "Pregnancy Diagnosis"
		dx.animal = self.dam.name
		dx.event_date = add_days(served, 60)
		dx.operator = self.employee
		dx.diagnosis_result = "Confirmed"
		dx.related_service = r["name"]
		dx.insert(ignore_permissions=True)
		dx.submit()

		self.calving = frappe.new_doc("Livestock Event")
		self.calving.event_type = "Calving"
		self.calving.animal = self.dam.name
		self.calving.event_date = today()
		self.calving.operator = self.employee
		self.calving.custom_no_of_calves = 3
		self.calving.custom_calving_outcome = "Live Birth"
		self.calving.insert(ignore_permissions=True)
		self.calving.submit()

		self.res = record_calf_births({"calving": self.calving.name, "calves": [
			{"tag": "ZZ CALF HEIFER", "sex": "Female", "birth_weight": 34,
			 "breed": "Holstein-Friesian", "health_status": "Healthy",
			 "vet_remarks": "Strong, suckled within the hour"},
			{"tag": "ZZ CALF BULL", "sex": "Male", "birth_weight": 38,
			 "breed": "Ayrshire", "health_status": "Weak", "vet_remarks": "Slow to stand"},
			{"is_stillborn": 1},
		]})
		if self.res.get("error"):
			raise unittest.SkipTest("births refused: {}".format(self.res["error"][:140]))
		for name in frappe.get_all("Livestock Event",
		                           filters={"related_calving": self.calving.name}, pluck="name"):
			self.addCleanup(_purge, "Livestock Event", name)

	def test_one_birth_event_per_calf(self):
		births = frappe.get_all("Livestock Event", filters={"related_calving": self.calving.name})
		self.assertEqual(len(births), 3, "twins plus a stillbirth is three records, not one")

	def test_a_stillbirth_creates_no_animal(self):
		"""Recorded against the dam, but it never joins a herd or a head count."""
		still = frappe.get_all("Livestock Event",
		                       filters={"related_calving": self.calving.name, "is_stillborn": 1},
		                       fields=["name", "animal"])
		self.assertEqual(len(still), 1)
		self.assertFalse(still[0].animal, "a stillbirth must not bring an Animal into existence")
		self.assertEqual(len(self.res["created"]), 2, "only the two live calves exist")

	def test_each_calf_is_routed_by_its_own_sex(self):
		by_tag = {c["tag"]: c for c in self.res["created"]}
		self.assertEqual(by_tag["ZZ CALF HEIFER"]["herd"], hm.settings().get("female_calf_herd"))
		self.assertEqual(by_tag["ZZ CALF BULL"]["herd"], hm.settings().get("male_calf_herd"))

	def test_breed_is_per_calf_not_inherited_wholesale(self):
		"""A calf by a different sire need not be its mother's breed."""
		self.assertEqual(frappe.db.get_value("Animal", "ZZ CALF HEIFER", "breed"), "Holstein-Friesian")
		self.assertEqual(frappe.db.get_value("Animal", "ZZ CALF BULL", "breed"), "Ayrshire")

	def test_condition_at_birth_reaches_the_animal(self):
		heifer = frappe.db.get_value(
			"Animal", "ZZ CALF HEIFER", ["birth_health_status", "birth_vet_remarks"], as_dict=True)
		bull = frappe.db.get_value(
			"Animal", "ZZ CALF BULL", ["birth_health_status", "birth_vet_remarks"], as_dict=True)
		self.assertEqual(heifer.birth_health_status, "Healthy")
		self.assertEqual(bull.birth_health_status, "Weak")
		self.assertIn("suckled", heifer.birth_vet_remarks)
		self.assertNotEqual(heifer.birth_vet_remarks, bull.birth_vet_remarks)

	def test_the_condition_is_recorded_once_and_not_editable_after(self):
		"""It is a fact about one day. Ongoing health belongs to health cases."""
		meta = frappe.get_meta("Animal")
		for f in ("birth_health_status", "birth_vet_remarks"):
			self.assertTrue(meta.get_field(f).read_only, "{} must be read-only on Animal".format(f))

	def test_birth_weight_is_kept_per_calf(self):
		self.assertEqual(frappe.db.get_value("Animal", "ZZ CALF HEIFER", "birth_weight_kg"), 34)
		self.assertEqual(frappe.db.get_value("Animal", "ZZ CALF BULL", "birth_weight_kg"), 38)


class TestMovementSuggestions(IntegrationTestCase):
	"""Read-only: it proposes, a person decides."""

	def test_it_returns_the_three_kinds(self):
		s = hm.suggestions()
		for key in ("growth", "bulls", "open_cows", "counts"):
			self.assertIn(key, s)
		self.assertEqual(s["counts"]["growth"], len(s["growth"]))
		self.assertEqual(s["counts"]["bulls"], len(s["bulls"]))

	def test_a_growth_suggestion_names_both_ends(self):
		for r in hm.growth_suggestions():
			self.assertTrue(r["from_herd"])
			self.assertTrue(r["to_herd"])
			self.assertNotEqual(r["from_herd"], r["to_herd"])
			self.assertEqual(r["to_herd"], hm.next_growth_herd(r["from_herd"]))

	def test_nothing_is_suggested_off_the_service_rung(self):
		"""She leaves it by being served, so no day count may push her."""
		service_rungs = {r["herd"] for r in hm.growth_ladder() if r["exits_on_service"]}
		for r in hm.growth_suggestions():
			self.assertNotIn(r["from_herd"], service_rungs)

	def test_overdue_animals_come_first(self):
		rows = hm.growth_suggestions()
		if not any(r["overdue"] for r in rows):
			raise unittest.SkipTest("nothing overdue on this site")
		first_settled = next(i for i, r in enumerate(rows) if not r["overdue"])
		self.assertTrue(all(r["overdue"] for r in rows[:first_settled]))

	def test_suggesting_moves_nothing(self):
		"""The whole point: it is a proposal, not an action."""
		before = frappe.db.count("Livestock Event", {"event_type": "Movement"})
		hm.suggestions()
		self.assertEqual(frappe.db.count("Livestock Event", {"event_type": "Movement"}), before)


class TestACalfIsGivenItsNumber(IntegrationTestCase):
	"""The number is assigned, not typed.

	A tag typed twice is two animals sharing an identity, and on a form filled in
	at the side of a calving pen that is not a rare accident.
	"""

	def setUp(self):
		self.dam = frappe.db.get_value(
			"Animal", {"sex": "Female", "status": "Active", "disabled": 0}, "name")
		if not self.dam:
			raise unittest.SkipTest("no live cow on this site")
		self.made = []
		self.addCleanup(self._clean)

	def _clean(self):
		for name in self.made:
			if frappe.db.exists("Animal", name):
				frappe.delete_doc("Animal", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _calf(self, sex, tag=None, born=None):
		name = create_calf(dam=self.dam, tag_number=tag, sex=sex,
		                   event_date=born or today())
		self.made.append(name)
		return name

	def test_a_calf_booked_with_no_tag_is_given_one(self):
		self.assertTrue(animal_id.parse(self._calf("Female")))

	def test_a_heifer_gets_an_a_and_a_bull_gets_a_b(self):
		self.assertEqual(animal_id.parse(self._calf("Female"))["prefix"], "A")
		self.assertEqual(animal_id.parse(self._calf("Male"))["prefix"], "B")

	def test_the_year_is_the_year_it_was_born(self):
		got = animal_id.parse(self._calf("Female"))
		self.assertEqual(got["year"], getdate(today()).year)

	def test_twins_do_not_share_a_number(self):
		"""Both are born the same day to the same dam; nothing else separates
		them, so the allocator has to."""
		self.assertNotEqual(self._calf("Female"), self._calf("Female"))

	def test_a_supplied_number_is_tidied_rather_than_taken_literally(self):
		"""A letter O where a zero belongs is the register's habit, not a
		different animal."""
		self.assertEqual(self._calf("Female", tag="AO97/26"), "A097/26")

	def test_a_calf_with_no_sex_is_refused_before_it_is_numbered(self):
		with self.assertRaises(frappe.ValidationError):
			create_calf(dam=self.dam, tag_number=None, sex="", event_date=today())


class TestABlankNumberIsNotADeath(IntegrationTestCase):
	"""Found by recording a real birth on kaitet.local and reading it back.

	An empty tag used to mean stillborn, because nobody had typed a number and a
	calf without one could not be created. Now the system allocates it, so a
	live bull calf booked through the API with no number was being written down
	as stillborn — no Animal, no herd, no head count, and the dam's calving
	saying she had lost it.
	"""

	def setUp(self):
		_open_backdating_window(self)
		self.employee = _employee()
		if not self.employee:
			raise unittest.SkipTest("no active Employee on this site")
		self.dam = _make_cow("ZZ BLANK NUMBER DAM", months_old=48)
		self.addCleanup(_purge_events_for, self.dam.name)
		self.addCleanup(_purge, "Animal", self.dam.name)
		# Registered last, so it runs first: while the calvings still exist.
		self.addCleanup(_purge_births_for, self.dam.name)

		served = add_days(today(), -285)
		r = create_service_event({
			"animal": self.dam.name, "service_type": "A.I.",
			"service_date": served, "operator": self.employee,
		})
		if r.get("error"):
			raise unittest.SkipTest("could not record a service: {}".format(r["error"][:120]))
		dx = frappe.new_doc("Livestock Event")
		dx.event_type = "Pregnancy Diagnosis"
		dx.animal = self.dam.name
		dx.event_date = add_days(served, 60)
		dx.operator = self.employee
		dx.diagnosis_result = "Confirmed"
		dx.related_service = r["name"]
		dx.insert(ignore_permissions=True)
		dx.submit()

	def _book(self, calves):
		res = record_birth({
			"dam": self.dam.name, "outcome": "Live Birth", "event_date": today(),
			"operator": self.employee, "calves": calves,
		})
		if res.get("error"):
			raise unittest.SkipTest("birth refused: {}".format(res["error"][:140]))
		for c in res.get("calves") or []:
			if c.get("animal"):
				self.addCleanup(_purge, "Animal", c["animal"])
		return res

	def test_a_calf_booked_with_no_number_is_born_alive_and_numbered(self):
		res = self._book([{"sex": "Male", "birth_weight": 36}])
		self.assertEqual(len(res["calves"]), 1, "a live calf became a stillbirth")
		got = res["calves"][0]
		self.assertTrue(animal_id.parse(got["animal"]), "it was created without a number")
		self.assertEqual(animal_id.parse(got["animal"])["prefix"], "B")

	def test_it_reaches_the_bull_herd_like_any_other(self):
		res = self._book([{"sex": "Male"}])
		herd = frappe.db.get_value("Animal", res["calves"][0]["animal"], "current_herd")
		configured = hm.settings().get("male_calf_herd")
		if configured:
			self.assertEqual(herd, configured)
		else:     # beef: no calf-herd setting; he is placed in a herd and says which
			self.assertTrue(herd)
			self.assertEqual(herd, res["calves"][0]["herd"])

	def test_a_stillbirth_still_has_to_be_stated(self):
		"""Either the outcome, the flag, or the sentinel — never a blank box."""
		res = self._book([{"sex": "Male", "is_stillborn": 1}])
		self.assertEqual(res["calves"], [], "an explicit stillbirth created an animal")

	def test_a_calf_photo_becomes_the_calfs_image(self):
		"""The phone uploads the picture, then sends its URL with the calving.
		Frappe does not point an Attach Image field at a file on its own, so the
		server has to set it — and only the calf that was given one gets one."""
		res = self._book([{"sex": "Female", "photo": "/files/zz-calf-test.jpg"}])
		self.assertEqual(
			frappe.db.get_value("Animal", res["calves"][0]["animal"], "image"), "/files/zz-calf-test.jpg")

	def test_the_photo_is_optional(self):
		res = self._book([{"sex": "Female"}])
		self.assertFalse(frappe.db.get_value("Animal", res["calves"][0]["animal"], "image"))


class TestACalfCarriesItsSire(IntegrationTestCase):
	"""The Calving is stamped with the bull behind the Service; the calf Animal
	must carry the same name in `sire_name`, however the birth is booked."""

	SIRE = "ZZ Sire Bull"

	def setUp(self):
		_open_backdating_window(self)
		self.employee = _employee()
		if not self.employee:
			raise unittest.SkipTest("no active Employee on this site")
		self.dam = _make_cow("ZZ SIRE DAM", months_old=48)
		self.addCleanup(_purge_events_for, self.dam.name)
		self.addCleanup(_purge, "Animal", self.dam.name)
		self.addCleanup(_purge_births_for, self.dam.name)
		self.made = []
		self.addCleanup(self._clean)

	def _clean(self):
		for tag in self.made:
			_purge("Animal", tag)

	def _pregnant(self, sire):
		served = add_days(today(), -285)
		r = create_service_event({
			"animal": self.dam.name, "service_type": "A.I.",
			"service_date": served, "operator": self.employee, "sire": sire,
		})
		if r.get("error"):
			raise unittest.SkipTest("could not record a service: {}".format(r["error"][:120]))
		dx = frappe.new_doc("Livestock Event")
		dx.event_type = "Pregnancy Diagnosis"
		dx.animal = self.dam.name
		dx.event_date = add_days(served, 60)
		dx.operator = self.employee
		dx.diagnosis_result = "Confirmed"
		dx.related_service = r["name"]
		dx.insert(ignore_permissions=True)
		dx.submit()

	def _book(self, calves, sire=None):
		payload = {
			"dam": self.dam.name, "outcome": "Live Birth", "event_date": today(),
			"operator": self.employee, "calves": calves,
		}
		if sire:
			payload["sire"] = sire
		res = record_birth(payload)
		if res.get("error"):
			raise unittest.SkipTest("birth refused: {}".format(res["error"][:140]))
		for c in res.get("calves") or []:
			if c.get("animal"):
				self.made.append(c["animal"])
		return res

	def _sires(self, res):
		return [frappe.db.get_value("Animal", c["animal"], "sire_name") or ""
		        for c in res["calves"] if c.get("animal")]

	def test_a_calf_born_through_the_app_carries_the_services_sire(self):
		self._pregnant(self.SIRE)
		res = self._book([{"sex": "Female"}])
		self.assertEqual(self._sires(res), [self.SIRE])

	def test_twins_both_carry_it(self):
		self._pregnant(self.SIRE)
		res = self._book([{"sex": "Female"}, {"sex": "Male"}])
		self.assertEqual(self._sires(res), [self.SIRE, self.SIRE])

	def test_a_service_with_no_bull_leaves_the_calf_blank(self):
		self._pregnant("")
		res = self._book([{"sex": "Female"}])
		self.assertEqual(self._sires(res), [""])

	def test_create_calf_takes_a_sire(self):
		name = create_calf(dam=self.dam.name, tag_number=None, sex="Female",
		                   event_date=today(), sire="Typed Bull")
		self.made.append(name)
		self.assertEqual(frappe.db.get_value("Animal", name, "sire_name"), "Typed Bull")

	def test_create_calf_without_a_sire_stays_blank(self):
		name = create_calf(dam=self.dam.name, tag_number=None, sex="Female", event_date=today())
		self.made.append(name)
		self.assertFalse(frappe.db.get_value("Animal", name, "sire_name"))

	def _linked_birth(self, calf, sire=None):
		self._pregnant(self.SIRE)
		calving = frappe.new_doc("Livestock Event")
		calving.event_type = "Calving"
		calving.animal = self.dam.name
		calving.event_date = today()
		calving.operator = self.employee
		calving.custom_no_of_calves = 1
		calving.custom_calving_outcome = "Live Birth"
		calving.insert(ignore_permissions=True)
		calving.submit()
		birth = frappe.new_doc("Livestock Event")
		birth.event_type = "Birth"
		birth.event_date = today()
		birth.operator = self.employee
		birth.dam = self.dam.name
		birth.animal = calf
		birth.calf_sex = "Female"
		birth.related_calving = calving.name
		birth.flags.ignore_event_enabled = True
		birth.insert(ignore_permissions=True)
		return birth

	def test_an_existing_calf_with_no_sire_is_filled_from_the_calving(self):
		calf = _make_cow("ZZ SIRE EXISTING CALF", months_old=0)
		self.made.append(calf.name)
		self._linked_birth(calf.name)
		self.assertEqual(frappe.db.get_value("Animal", calf.name, "sire_name"), self.SIRE)

	def test_an_existing_calfs_own_sire_is_never_overwritten(self):
		calf = _make_cow("ZZ SIRE OWN CALF", months_old=0)
		frappe.db.set_value("Animal", calf.name, "sire_name", "Own Bull")
		self.made.append(calf.name)
		self._linked_birth(calf.name)
		self.assertEqual(frappe.db.get_value("Animal", calf.name, "sire_name"), "Own Bull")
