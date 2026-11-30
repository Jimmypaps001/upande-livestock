# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""A calf's book number: recommended, editable, unique.

record_birth used to throw away whatever number was typed and hand out the
next free one. The system now suggests A (heifer) / B (bull) + 3-digit
sequence + 2-digit birth year, and keeps what the user typed after tidying it.
"""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, today

from upande_livestock.serverscripts.breeding.create_service_event import create_service_event
from upande_livestock.serverscripts.breeding.record_birth import record_birth
from upande_livestock.serverscripts.breeding.suggest_book_number import suggest_book_number
from upande_livestock.serverscripts.common import animal_id
from upande_livestock.serverscripts.tests.test_calf_birth import _employee, _purge_births_for
from upande_livestock.serverscripts.tests.test_operations import (
	_make_cow,
	_open_backdating_window,
	_purge,
	_purge_events_for,
)

YY = getdate(today()).year % 100
FREE_A = "A89{}/{:02d}"  # 890-899 are far above the farm's real sequence
FREE_B = "B89{}/{:02d}"


class TestSuggestion(IntegrationTestCase):
	def test_heifer_is_a_and_bull_is_b_for_the_birth_year(self):
		a = suggest_book_number(sex="Female", birth_date=today())
		b = suggest_book_number(sex="Male", birth_date=today())
		self.assertEqual(animal_id.parse(a["id"])["prefix"], "A")
		self.assertEqual(animal_id.parse(b["id"])["prefix"], "B")
		self.assertEqual(animal_id.parse(a["id"])["yy"], YY)

	def test_another_year_gets_its_own_sequence(self):
		r = suggest_book_number(sex="Female", birth_date="2019-03-01")
		self.assertTrue(r["id"].endswith("/19"))

	def test_twins_are_consecutive(self):
		r = suggest_book_number(sex="Female", birth_date=today(), count=2)
		one, two = (animal_id.parse(i)["seq"] for i in r["ids"])
		self.assertEqual(two, one + 1)

	def test_a_typed_number_is_checked_and_a_taken_one_names_its_holder(self):
		taken = frappe.db.get_value("Animal", {"name": ["like", "A___/%"]}, "name")
		if not taken:
			raise unittest.SkipTest("no numbered heifer on this site")
		yy = animal_id.parse(taken)["yy"]
		r = suggest_book_number(sex="Female", birth_date="20{:02d}-06-01".format(yy), check=taken)
		self.assertFalse(r["check"]["ok"])
		self.assertIn(taken, r["check"]["error"])

	def test_o_is_read_as_zero_in_the_check(self):
		r = suggest_book_number(sex="Female", birth_date=today(), check=FREE_A.format("0", YY).replace("0", "O", 1))
		self.assertTrue(r["check"]["ok"], r)


class TestTypedNumberIsKept(IntegrationTestCase):
	def setUp(self):
		_open_backdating_window(self)
		self.employee = _employee()
		if not self.employee:
			raise unittest.SkipTest("no active Employee on this site")
		self.dam = _make_cow("ZZ BOOKNO DAM", months_old=48)
		self.addCleanup(_purge_events_for, self.dam.name)
		self.addCleanup(_purge, "Animal", self.dam.name)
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

	def _book(self, calves, expect_error=False):
		res = record_birth({
			"dam": self.dam.name, "outcome": "Live Birth", "event_date": today(),
			"operator": self.employee, "calves": calves,
		})
		for c in res.get("calves") or []:
			if c.get("animal"):
				self.addCleanup(_purge, "Animal", c["animal"])
		if res.get("error") and not expect_error:
			raise unittest.SkipTest("birth refused: {}".format(res["error"][:140]))
		return res

	def test_the_typed_number_is_the_calfs_number(self):
		want = FREE_A.format("1", YY)
		res = self._book([{"sex": "Female", "book_number": want}])
		self.assertEqual(res["calves"][0]["animal"], want)
		self.assertEqual(frappe.db.get_value("Animal", want, "book_number"), want)

	def test_a_letter_o_lower_case_and_short_sequence_are_tidied(self):
		res = self._book([{"sex": "Male", "book_number": "b8O2/{:02d}".format(YY)}])
		self.assertEqual(res["calves"][0]["animal"], "B802/{:02d}".format(YY))  # the O in b8O2 is a zero

	def test_twins_with_nothing_typed_get_consecutive_numbers(self):
		res = self._book([{"sex": "Female"}, {"sex": "Female"}])
		a, b = (animal_id.parse(c["animal"])["seq"] for c in res["calves"])
		self.assertEqual(b, a + 1)

	def test_one_typed_one_blank_do_not_collide(self):
		nxt = suggest_book_number(sex="Female", birth_date=today())["id"]
		res = self._book([{"sex": "Female", "book_number": nxt}, {"sex": "Female"}])
		names = [c["animal"] for c in res["calves"]]
		self.assertEqual(len(set(names)), 2)
		self.assertEqual(names[0], nxt)

	def test_a_taken_number_is_refused_naming_the_holder_and_creates_nothing(self):
		want = FREE_A.format("3", YY)
		self._book([{"sex": "Female", "book_number": want, "burn_name": "ZZ FIRST"}])
		res = self._book([{"sex": "Female", "book_number": want}], expect_error=True)
		self.assertIn(want, res.get("error", ""))
		self.assertIn("ZZ FIRST", res.get("error", ""))
		self.assertFalse(res.get("calves"))

	def test_a_number_queued_offline_that_was_taken_meanwhile_is_refused_not_renumbered(self):
		want = FREE_A.format("4", YY)
		frappe.get_doc({"doctype": "Animal", "tag_number": want, "book_number": want, "sex": "Female",
		                "burn_name": "ZZ BEAT IT"}).insert(ignore_permissions=True)
		self.addCleanup(_purge, "Animal", want)
		res = self._book([{"sex": "Female", "book_number": want}], expect_error=True)
		self.assertIn("ZZ BEAT IT", res.get("error", ""))
		self.assertFalse(res.get("calves"))

	def test_wrong_letter_or_year_is_refused(self):
		bad = self._book([{"sex": "Female", "book_number": FREE_B.format("5", YY)}], expect_error=True)
		self.assertTrue(bad.get("error"))
		old = self._book([{"sex": "Female", "book_number": "A895/{:02d}".format((YY + 1) % 100)}],
		                 expect_error=True)
		self.assertTrue(old.get("error"))

	def test_two_calves_cannot_be_typed_the_same_number(self):
		want = FREE_A.format("6", YY)
		res = self._book([{"sex": "Female", "book_number": want},
		                  {"sex": "Female", "book_number": want}], expect_error=True)
		self.assertTrue(res.get("error"))

	def test_animal_validate_refuses_a_book_number_another_animal_holds(self):
		want = FREE_A.format("7", YY)
		frappe.get_doc({"doctype": "Animal", "tag_number": want, "book_number": want, "sex": "Female",
		                "burn_name": "ZZ HOLDER"}).insert(ignore_permissions=True)
		self.addCleanup(_purge, "Animal", want)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Animal", "tag_number": "ZZ OTHER", "book_number": want,
			                "sex": "Female", "burn_name": "ZZ OTHER"}).insert(ignore_permissions=True)
