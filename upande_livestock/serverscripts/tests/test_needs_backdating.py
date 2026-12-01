# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Animals standing in a herd their records do not support.

The farm moved animals by its own herd list before the breeding history behind
those moves was on the system. Each rule here is one way a herd and the records
can disagree; each test builds the disagreement, checks the row, then enters
the missing record and checks the animal drops off.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from upande_livestock.serverscripts.breeding.create_abortion_event import create_abortion_event
from upande_livestock.serverscripts.breeding.create_pregnancy_diagnosis import (
	create_pregnancy_diagnosis,
)
from upande_livestock.serverscripts.breeding.needs_backdating import needs_backdating
from upande_livestock.serverscripts.common import backdate
from upande_livestock.serverscripts.common import herd_movement as hm
from upande_livestock.serverscripts.common import needs_backdating as nb
from upande_livestock.serverscripts.tests.test_operations import (
	_make_cow,
	_purge_events_for,
	_restore_backdating_window,
)

TAG = "NB-TEST-1"


def _employee():
	return frappe.db.get_value("Employee", {"status": "Active"}, "name")


def _tidy(animal):
	_purge_events_for(animal)
	if frappe.db.exists("Animal", animal):
		frappe.delete_doc("Animal", animal, force=True, ignore_permissions=True)
	frappe.db.commit()


def _event(animal, kind, on, **kw):
	doc = frappe.get_doc({
		"doctype": "Livestock Event",
		"animal": animal,
		"event_type": kind,
		"event_date": on,
		"operator": _employee(),
		**kw,
	}).insert(ignore_permissions=True)
	doc.submit()
	return doc


def _move(animal, herd, on):
	return _event(animal, "Movement", on, new_herd=herd)


def _row(animal=TAG):
	return next((r for r in nb.rows(animal)), None)


def _close_window(case):
	case.addCleanup(_restore_backdating_window)
	frappe.db.set_single_value("Livestock Settings", "custom_backdating_open", 0)


class _Base(IntegrationTestCase):
	def setUp(self):
		if not _employee():
			self.skipTest("no active Employee on this site")
		self.milking, self.carrying, self.service = (sorted(x) for x in nb.herd_classes())
		_tidy(TAG)
		self.addCleanup(_tidy, TAG)
		self.moved_on = add_days(today(), -4)

	def _cow_in(self, herd, months_old=30):
		_make_cow(TAG, months_old=months_old, herd=None)
		_move(TAG, herd, self.moved_on)
		self.assertEqual(frappe.db.get_value("Animal", TAG, "current_herd"), herd)


class TestHerdClasses(IntegrationTestCase):
	def test_a_herd_is_never_two_things_at_once(self):
		milking, carrying, service = nb.herd_classes()
		self.assertFalse(milking & carrying)
		self.assertFalse(milking & service)
		self.assertFalse(carrying & service)

	def test_the_classes_come_from_settings(self):
		milking, carrying, _service = nb.herd_classes()
		self.assertEqual(milking, set(hm.milking_herds()))
		for h in hm.dry_herds():
			if h not in milking:
				self.assertIn(h, carrying)


class TestUncalvedInMilk(_Base):
	def setUp(self):
		super().setUp()
		if not self.milking:
			self.skipTest("no milking herd configured")
		self._cow_in(self.milking[0])

	def test_a_heifer_moved_into_milk_is_flagged_with_the_day_she_moved(self):
		r = _row()
		self.assertIsNotNone(r)
		self.assertEqual(r["rule"], nb.UNCALVED_IN_MILK)
		self.assertEqual(r["herd"], self.milking[0])
		self.assertEqual(r["since"], str(self.moved_on))
		self.assertEqual(r["missing"], "No calving recorded")
		self.assertEqual(r["book_number"], TAG)

	def test_with_nothing_on_file_the_first_record_is_the_service(self):
		self.assertEqual(_row()["step"]["event_type"], "Service")
		self.assertEqual(_row()["step"]["view"], "service")

	def test_with_an_open_service_the_first_record_is_the_check(self):
		_event(TAG, "Service", add_days(today(), -300), service_date=add_days(today(), -300))
		self.assertEqual(_row()["step"]["event_type"], "Pregnancy Diagnosis")

	def test_carrying_the_first_record_is_her_calving(self):
		_event(TAG, "Service", add_days(today(), -300), service_date=add_days(today(), -300),
		       pregnancy_confirmation_status="Confirmed")
		r = _row()
		self.assertEqual(r["step"]["event_type"], "Calving")
		self.assertEqual(r["action"], "Record her calving")

	def test_a_legacy_calving_date_on_the_animal_counts(self):
		frappe.db.set_value("Animal", TAG, "last_calving_date", add_days(today(), -90))
		self.assertIsNone(_row())

	def test_recording_her_calving_drops_her_off(self):
		served = add_days(today(), -300)
		_event(TAG, "Service", served, service_date=served, pregnancy_confirmation_status="Confirmed")
		_event(TAG, "Calving", add_days(today(), -10), custom_calving_outcome="Still Birth",
		       custom_no_of_calves=1)
		self.assertIsNone(_row())

	def test_dried_off_after_her_last_calving_is_flagged_again(self):
		frappe.db.set_value("Animal", TAG, "last_calving_date", add_days(today(), -400))
		_event(TAG, "Drying Off", add_days(today(), -60))
		r = _row()
		self.assertIsNotNone(r)
		self.assertTrue(r["missing"].startswith("Dried off on"))

	def test_a_bull_is_never_flagged(self):
		frappe.db.set_value("Animal", TAG, "sex", "Male")
		self.assertIsNone(_row())

	def test_a_retired_animal_is_never_flagged(self):
		frappe.db.set_value("Animal", TAG, "status", "Sold")
		self.assertIsNone(_row())


class TestOpenInDryHerd(_Base):
	def setUp(self):
		super().setUp()
		if not self.carrying:
			self.skipTest("no dry or in-calf herd configured")
		self._cow_in(self.carrying[0], months_old=30)

	def test_a_dry_herd_animal_with_no_confirmed_pregnancy_is_flagged(self):
		r = _row()
		self.assertEqual(r["rule"], nb.OPEN_IN_DRY_HERD)
		self.assertEqual(r["step"]["event_type"], "Service")

	def test_served_only_asks_for_the_check(self):
		_event(TAG, "Service", add_days(today(), -150), service_date=add_days(today(), -150))
		r = _row()
		self.assertEqual(r["step"]["event_type"], "Pregnancy Diagnosis")
		self.assertEqual(r["action"], "Record the pregnancy check")

	def test_carrying_settles_it(self):
		_event(TAG, "Service", add_days(today(), -150), service_date=add_days(today(), -150),
		       pregnancy_confirmation_status="Confirmed")
		self.assertIsNone(_row())

	def test_calved_after_arriving_is_a_move_not_history(self):
		frappe.db.set_value("Animal", TAG, "last_calving_date", today())
		self.assertIsNone(_row())


class TestCarryingInServiceHerd(_Base):
	def setUp(self):
		super().setUp()
		if not self.service:
			self.skipTest("no service rung configured")
		_make_cow(TAG, months_old=24, herd=None)
		served = add_days(today(), -150)
		self.service_ev = _event(TAG, "Service", served, service_date=served,
		                         pregnancy_confirmation_status="Confirmed")

	def test_confirmed_before_she_was_moved_there_is_flagged(self):
		_event(TAG, "Pregnancy Diagnosis", add_days(today(), -100), diagnosis_result="Confirmed",
		       diagnosis_date=add_days(today(), -100), related_service=self.service_ev.name)
		_move(TAG, self.service[0], self.moved_on)
		r = _row()
		self.assertEqual(r["rule"], nb.CARRYING_IN_SERVICE)
		self.assertEqual(r["step"]["event_type"], "Abortion")
		self.assertEqual([a["event_type"] for a in r["alternatives"]], ["Calving"])

	def test_confirmed_after_she_arrived_is_a_pending_move(self):
		_move(TAG, self.service[0], add_days(today(), -120))
		_event(TAG, "Pregnancy Diagnosis", add_days(today(), -100), diagnosis_result="Confirmed",
		       diagnosis_date=add_days(today(), -100), related_service=self.service_ev.name)
		self.assertIsNone(_row())

	def test_never_moved_there_is_not_flagged(self):
		frappe.db.set_value("Animal", TAG, "current_herd", self.service[0])
		_event(TAG, "Pregnancy Diagnosis", add_days(today(), -100), diagnosis_result="Confirmed",
		       diagnosis_date=add_days(today(), -100), related_service=self.service_ev.name)
		self.assertIsNone(_row())


class TestTheAllowance(_Base):
	"""Window closed: only a flagged animal, only the records that settle her."""

	def setUp(self):
		super().setUp()
		if not self.milking:
			self.skipTest("no milking herd configured")
		self._cow_in(self.milking[0])
		served = add_days(today(), -300)
		_event(TAG, "Service", served, service_date=served)
		_close_window(self)

	def test_the_types_that_settle_her_are_let_through(self):
		for t in ("Service", "Pregnancy Diagnosis", "Calving"):
			backdate.assert_allowed(True, TAG, t)

	def test_a_type_that_cannot_settle_her_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			backdate.assert_allowed(True, TAG, "Abortion")

	def test_without_an_animal_it_is_still_refused(self):
		with self.assertRaises(frappe.ValidationError):
			backdate.assert_allowed(True)

	def test_a_backdated_check_records_and_is_stamped(self):
		res = create_pregnancy_diagnosis({
			"animal": TAG, "diagnosis_result": "Confirmed",
			"diagnosis_date": add_days(today(), -250), "operator": _employee(),
		})
		self.assertTrue(res.get("ok"), res.get("error"))
		self.assertEqual(frappe.db.get_value("Livestock Event", res["name"], "custom_is_backdated"), 1)
		# One step on: now carrying, the calving is what is missing.
		self.assertEqual(_row()["step"]["event_type"], "Calving")

	def test_an_animal_off_the_list_is_refused(self):
		frappe.db.set_value("Animal", TAG, "last_calving_date", add_days(today(), -30))
		res = create_pregnancy_diagnosis({
			"animal": TAG, "diagnosis_result": "Confirmed",
			"diagnosis_date": add_days(today(), -250), "operator": _employee(),
		})
		self.assertIn("Backdating is closed", res.get("error") or "")

	def test_an_abortion_is_refused_for_her(self):
		res = create_abortion_event({
			"animal": TAG, "abortion_cause": "Unknown", "event_date": add_days(today(), -20),
			"operator": _employee(),
		})
		self.assertIn("Backdating is closed", res.get("error") or "")


class TestTheEndpoint(_Base):
	def setUp(self):
		super().setUp()
		if not self.milking:
			self.skipTest("no milking herd configured")
		self._cow_in(self.milking[0])

	def test_it_groups_and_counts(self):
		res = needs_backdating()
		self.assertTrue(res.get("ok"), res.get("error"))
		self.assertEqual(res["count"], len(res["rows"]))
		self.assertIn(TAG, [r["animal"] for r in res["rows"]])
		self.assertEqual(sum(len(g["rows"]) for g in res["groups"]), res["count"])
		self.assertIn("may_record", res)
		self.assertIn("backdating_open", res)

	def test_one_animal(self):
		res = needs_backdating(animal=TAG)
		self.assertEqual([r["animal"] for r in res["rows"]], [TAG])

	def test_a_user_who_may_not_read_events_is_refused(self):
		frappe.set_user("Guest")
		try:
			res = needs_backdating()
		finally:
			frappe.set_user("Administrator")
		self.assertIn("error", res)
		self.assertNotIn("rows", res)


class TestTheDailyDigest(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(self._tidy)
		self._tidy()

	def _tidy(self):
		for name in frappe.get_all("Livestock Alert", {"alert_kind": nb.KIND}, pluck="name"):
			frappe.db.delete("Notification Log", {"document_type": "Livestock Alert", "document_name": name})
			frappe.delete_doc("Livestock Alert", name, force=True, ignore_permissions=True)

	def _rows(self, n):
		return [{"animal": f"X{i}", "rule": nb.UNCALVED_IN_MILK} for i in range(n)]

	def test_one_alert_one_notification_per_person(self):
		with patch.object(nb, "rows", return_value=self._rows(3)):
			first = nb.raise_digest()
			again = nb.raise_digest()
		self.assertEqual(first["animals"], 3)
		self.assertEqual(first["alert"], again["alert"])
		self.assertEqual(again["notified"], 0)
		self.assertEqual(frappe.db.count("Livestock Alert", {"alert_kind": nb.KIND, "status": "Open"}), 1)
		msg = frappe.db.get_value("Livestock Alert", first["alert"], "message")
		self.assertIn("needs to be backdated", msg)
		self.assertIn("3 animals", msg)
		audience = set(frappe.get_all("Notification Log", {"document_name": first["alert"]}, pluck="for_user"))
		from upande_livestock.serverscripts.common import notifications
		self.assertEqual(audience, set(notifications.audience_for_alert(nb.KIND)))

	def test_yesterdays_digest_is_replaced(self):
		with patch.object(nb, "rows", return_value=self._rows(2)):
			first = nb.raise_digest()
		frappe.db.set_value("Livestock Alert", first["alert"], "alert_date", add_days(today(), -1))
		with patch.object(nb, "rows", return_value=self._rows(2)):
			second = nb.raise_digest()
		self.assertNotEqual(first["alert"], second["alert"])
		self.assertEqual(frappe.db.get_value("Livestock Alert", first["alert"], "status"), "Dismissed")

	def test_an_empty_list_settles_the_digest(self):
		with patch.object(nb, "rows", return_value=self._rows(1)):
			first = nb.raise_digest()
		with patch.object(nb, "rows", return_value=[]):
			out = nb.raise_digest()
		self.assertEqual(out["animals"], 0)
		self.assertEqual(frappe.db.get_value("Livestock Alert", first["alert"], "status"), "Dismissed")

	def test_the_kind_is_filed_under_breeding_and_its_audience_records_breeding(self):
		from upande_livestock.serverscripts.alerts._shared import CATEGORY_OF_KIND
		from upande_livestock.serverscripts.common.notifications import ROLES_FOR_KIND
		self.assertEqual(CATEGORY_OF_KIND[nb.KIND], "breeding")
		self.assertIn("Livestock Breeder", ROLES_FOR_KIND[nb.KIND])
		self.assertNotIn("Livestock Milker", ROLES_FOR_KIND[nb.KIND])
