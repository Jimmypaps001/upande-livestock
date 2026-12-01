# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""A drying off moves the cow, as a real Movement.

Seen on live 1 Dec: a Drying Off recorded new_herd and the cow stayed in the
milking herd, because only Movement events move animals. Calving already solved
the same problem by posting a Movement for the dam; drying off now does too,
and cancelling the drying off cancels that Movement.
"""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from upande_livestock.serverscripts.breeding.create_drying_off_event import create_drying_off_event
from upande_livestock.serverscripts.common import herd_movement as hm
from upande_livestock.serverscripts.mobile.record_animal_event import record_animal_event
from upande_livestock.serverscripts.tests.test_operations import _make_cow, _purge, _purge_events_for

TAG = "ZZ DRY MOVE"
MILKING = "Lactating group 1"


def _herd(animal):
	return frappe.db.get_value("Animal", animal, "current_herd")


def _count(herd):
	return frappe.db.get_value("Herds", herd, "number_of_animals")


class TestDryingOffMovesTheCow(IntegrationTestCase):
	def setUp(self):
		self.employee = frappe.db.get_value("Employee", {"status": "Active"}, "name")
		if not self.employee:
			raise unittest.SkipTest("no active Employee on this site")
		self.destination = hm.dry_off_destination()["herd"]
		if not self.destination or not frappe.db.exists("Herds", MILKING):
			raise unittest.SkipTest("no dry-off destination or milking herd on this site")
		_purge_events_for(TAG)
		_purge("Animal", TAG)
		self.addCleanup(_purge, "Animal", TAG)
		self.addCleanup(_purge_events_for, TAG)
		self.cow = _make_cow(TAG, months_old=48, herd=MILKING)

	def _dry_off(self, **extra):
		r = create_drying_off_event({"animal": TAG, "operator": self.employee, **extra})
		self.assertFalse(r.get("error"), r.get("error"))
		return r

	def _moves(self, docstatus=1):
		return frappe.get_all(
			"Livestock Event",
			filters={"animal": TAG, "event_type": "Movement", "docstatus": docstatus},
			fields=["name", "event_date", "new_herd", "current_herd", "remarks",
			        "reference_doctype", "reference_name", "operator"],
		)

	def test_the_cow_lands_in_the_dry_herd(self):
		r = self._dry_off()
		self.assertEqual(r["new_herd"], self.destination)
		self.assertEqual(_herd(TAG), self.destination)

	def test_the_move_is_a_movement_pointing_back_at_the_drying_off(self):
		r = self._dry_off()
		moves = self._moves()
		self.assertEqual(len(moves), 1)
		m = moves[0]
		self.assertEqual(m.new_herd, self.destination)
		self.assertEqual(m.current_herd, MILKING)
		self.assertEqual(str(m.event_date), str(today()))
		self.assertEqual(m.operator, self.employee)
		self.assertEqual((m.reference_doctype, m.reference_name), ("Livestock Event", r["name"]))
		self.assertIn(r["name"], m.remarks or "")

	def test_the_headcounts_follow_her(self):
		before_from, before_to = _count(MILKING), _count(self.destination)
		self._dry_off()
		self.assertEqual(_count(MILKING), before_from - 1)
		self.assertEqual(_count(self.destination), before_to + 1)

	def test_a_chosen_herd_is_honoured(self):
		other = "INCALF HEIFERS"
		if other == self.destination or not frappe.db.exists("Herds", other):
			raise unittest.SkipTest("no alternative herd")
		self._dry_off(new_herd=other)
		self.assertEqual(_herd(TAG), other)

	def test_no_second_move_when_she_is_already_there(self):
		frappe.db.set_value("Animal", TAG, "current_herd", self.destination)
		self._dry_off()
		self.assertEqual(self._moves(), [])
		self.assertEqual(_herd(TAG), self.destination)

	def test_the_phone_path_moves_her_too(self):
		r = record_animal_event({"type": "Drying Off", "animal": TAG, "operator": self.employee})
		self.assertFalse(r.get("error"), r.get("error"))
		self.assertEqual(frappe.db.get_value("Livestock Event", r["name"], "new_herd"), self.destination)
		self.assertEqual(_herd(TAG), self.destination)
		self.assertEqual(len(self._moves()), 1)

	def test_a_desk_drying_off_with_no_herd_falls_back_to_the_setting(self):
		doc = frappe.new_doc("Livestock Event")
		doc.event_type = "Drying Off"
		doc.animal = TAG
		doc.event_date = today()
		doc.operator = self.employee
		doc.insert(ignore_permissions=True)
		self.assertEqual(doc.new_herd, self.destination)
		doc.submit()
		self.assertEqual(_herd(TAG), self.destination)

	def test_cancelling_the_drying_off_cancels_the_move_and_puts_her_back(self):
		r = self._dry_off()
		before_from = _count(MILKING)
		frappe.get_doc("Livestock Event", r["name"]).cancel()
		self.assertEqual(self._moves(), [])
		self.assertEqual(len(self._moves(docstatus=2)), 1)
		self.assertEqual(_herd(TAG), MILKING)
		self.assertEqual(_count(MILKING), before_from + 1)
