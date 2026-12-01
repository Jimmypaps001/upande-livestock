# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""A recorded death of an insured animal opens a Claim case; nothing is drafted on the legacy claim.

There is one way to claim: the Claim case (route B). The farm is certainly in front of the system
when it records the death, so an insured death lands the case at Death Confirmed for the Accountant,
carrying the cause and date. Cover is read from Upande Asset (asset_cover), stubbed here.
"""

from unittest import mock

import frappe
from upande_livestock.serverscripts.tests.herd_fixture import cow_herd
from frappe.tests import IntegrationTestCase

from upande_livestock.serverscripts.common import asset_cover, claims, culling
from upande_livestock.serverscripts.culling.record_mortality import record_mortality
from upande_livestock.serverscripts.tests.test_culling import _employee, _tidy
from upande_livestock.serverscripts.tests.test_operations import _make_cow

ANIMAL = "CULL-INS-1"
UNINSURED = "CULL-INS-2"
INSURED = {"state": "insured", "sumInsured": 100000, "insurer": "Test Mutual", "asset": None}
NONE = {"state": "none", "sumInsured": None, "insurer": None, "asset": None}


def _drop_cases(animal):
	for n in frappe.get_all("Livestock Disposal", filters={"animal": animal, "custom_cull_flow": culling.CLAIM},
	                        pluck="name"):
		frappe.delete_doc("Livestock Disposal", n, force=True, ignore_permissions=True)
	frappe.db.commit()


class TestAnInsuredDeathOpensAClaimCase(IntegrationTestCase):
	def setUp(self):
		_tidy(ANIMAL)
		_drop_cases(ANIMAL)
		_make_cow(ANIMAL, herd=cow_herd())
		self.addCleanup(_drop_cases, ANIMAL)
		self.addCleanup(_tidy, ANIMAL)

	def _die(self, cause="Disease — East Coast Fever", cover=INSURED):
		with mock.patch.object(asset_cover, "cover_for_animal", return_value=dict(cover)):
			got = record_mortality({"animal": ANIMAL, "death_cause": cause, "operator": _employee()})
		self.assertTrue(got.get("ok"), got.get("error"))
		return got

	def test_the_death_opens_a_claim_case_at_death_confirmed(self):
		got = self._die()
		case = frappe.get_doc("Livestock Disposal", got["claim"]["name"])
		self.assertEqual(case.custom_cull_flow, culling.CLAIM)
		self.assertEqual(case.custom_review_status, culling.DEATH_CONFIRMED)
		self.assertEqual(case.docstatus, 0)

	def test_the_case_carries_the_cause_and_the_sum_insured(self):
		got = self._die("Poisoning")
		case = frappe.get_doc("Livestock Disposal", got["claim"]["name"])
		self.assertEqual(case.custom_death_cause, "Poisoning")
		self.assertEqual(case.custom_sum_insured, 100000)

	def test_no_legacy_claim_is_drafted(self):
		before = frappe.db.count("Livestock Insurance Claim")
		self._die()
		self.assertEqual(frappe.db.count("Livestock Insurance Claim"), before)

	def test_an_open_claim_case_is_attached_to_not_duplicated(self):
		case = frappe.get_doc({
			"doctype": "Livestock Disposal", "animal": ANIMAL, "disposal_date": frappe.utils.today(),
			"disposal_type": "Condemned", "custom_cull_flow": culling.CLAIM,
			"custom_review_status": culling.AWAITING_CLAIM,
		}).insert(ignore_permissions=True)
		got = self._die("Predation")
		self.assertEqual(got["name"], case.name)
		case.reload()
		self.assertEqual(case.custom_review_status, culling.DEATH_CONFIRMED)
		self.assertEqual(case.custom_death_cause, "Predation")
		self.assertEqual(frappe.db.count("Livestock Disposal",
		                                 {"animal": ANIMAL, "custom_cull_flow": culling.CLAIM}), 1)


class TestAnUninsuredDeathIsStillADeath(IntegrationTestCase):
	def setUp(self):
		_tidy(UNINSURED)
		_drop_cases(UNINSURED)
		_make_cow(UNINSURED, herd=cow_herd())
		self.addCleanup(_drop_cases, UNINSURED)
		self.addCleanup(_tidy, UNINSURED)

	def test_no_cover_means_no_claim_case_and_no_complaint(self):
		with mock.patch.object(asset_cover, "cover_for_animal", return_value=dict(NONE)):
			got = record_mortality({"animal": UNINSURED, "death_cause": "Old age", "operator": _employee()})
		self.assertTrue(got.get("ok"), got.get("error"))
		self.assertIsNone(got.get("claim"))
		self.assertFalse(frappe.db.exists("Livestock Disposal", {"animal": UNINSURED, "custom_cull_flow": culling.CLAIM}))
		self.assertEqual(frappe.db.get_value("Animal", UNINSURED, "status"), "Dead")
