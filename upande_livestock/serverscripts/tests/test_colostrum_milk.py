# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Antibiotic and colostrum milk go into stock tagged; calves are fed the colostrum.

One milk item throughout. A colostrum milking is received into the colostrum store
under the "Milking - Colostrum" type and the "Colostrum milking" tag; an antibiotic
one into its own store, tagged, and counted as discarded; neither is saleable.
Feeding takes colostrum out of its store for the calves picked, with one Feeding
event per calf holding her own quantity, which her finances then read as an
Actual cost.
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, today
from erpnext.stock.utils import get_stock_balance

from upande_livestock.serverscripts.animals.animal_finances import animal_finances
from upande_livestock.serverscripts.common import colostrum, herd_movement
from upande_livestock.serverscripts.feeding.feed_calf_milk import feed_calf_milk, split_quantities
from upande_livestock.serverscripts.milking.create_milk_recording import create_milk_recording
from upande_livestock.serverscripts.milking.milk_by_herd import milk_by_herd

MARKER = "TEST-COLOSTRUM"
TAGS = ("ZZ-COW-1", "ZZ-COW-2", "ZZ-CALF-1", "ZZ-CALF-2")


def _cleanup():
	frappe.set_user("Administrator")
	for name in frappe.get_all("Livestock Event", filters={"animal": ["in", TAGS]}, pluck="name"):
		doc = frappe.get_doc("Livestock Event", name)
		if doc.docstatus == 1:
			doc.cancel()
		frappe.delete_doc("Livestock Event", name, force=True, ignore_permissions=True)
	for name in frappe.get_all("Milk Recording", filters={"remarks": ["like", f"%{MARKER}%"]}, pluck="name"):
		doc = frappe.get_doc("Milk Recording", name)
		if doc.docstatus == 1:
			doc.cancel()
		frappe.delete_doc("Milk Recording", name, force=True, ignore_permissions=True)
	for tag in TAGS:
		if frappe.db.exists("Animal", tag):
			frappe.delete_doc("Animal", tag, force=True, ignore_permissions=True)
	frappe.db.commit()


class TestSplit(IntegrationTestCase):
	def test_a_total_is_shared_and_adds_up(self):
		out = split_quantities(["A", "B", "C"], total=10)
		self.assertEqual(round(sum(out.values()), 3), 10.0)
		self.assertEqual(out["A"], 3.333)

	def test_each_calf_can_have_her_own_quantity(self):
		self.assertEqual(split_quantities(["A", "B"], per_animal={"A": 1, "B": 2.5}), {"A": 1.0, "B": 2.5})

	def test_nothing_without_a_quantity(self):
		self.assertEqual(split_quantities(["A"]), {})


class TestColostrumFlow(IntegrationTestCase):
	def setUp(self):
		self.herd = (herd_movement.milking_herds() or [None])[0]
		s = frappe.get_single("Livestock Settings")
		if not (self.herd and s.custom_milk_item and s.custom_milk_target_warehouse and s.custom_default_company):
			self.skipTest("this site has no milking herd or milk settings")
		self.calf_herd = frappe.db.get_value("Herds", {"name": ["!=", self.herd]}, "name") or self.herd
		self.employee = frappe.db.get_value("Employee", {}, "name")
		if not self.employee:
			self.skipTest("no Employee on this site")
		colostrum.ensure_setup()
		_cleanup()
		self.addCleanup(_cleanup)
		breed = frappe.db.get_value("Breed", {}, "name")
		for tag in TAGS:
			calf = "CALF" in tag
			frappe.get_doc({
				"doctype": "Animal", "tag_number": tag, "burn_name": tag, "sex": "Female", "status": "Active",
				"breed": breed, "current_herd": self.calf_herd if calf else self.herd,
				"date_of_birth": frappe.utils.add_days(today(), -10) if calf else frappe.utils.add_days(today(), -1500),
			}).insert(ignore_permissions=True)
		frappe.db.commit()
		self.item = colostrum.milk_item()

	def _milk(self, purpose, cows, kg, **extra):
		got = create_milk_recording({
			"herd": self.herd, "recording_date": today(), "total_yield_kg": kg, "milk_purpose": purpose,
			"animals": cows, "remarks": MARKER, "price_per_kg": 50, **extra,
		})
		return got

	def test_colostrum_goes_into_its_own_tagged_store(self):
		got = self._milk("Colostrum", [{"animal": "ZZ-COW-1", "yield_kg": 6}, {"animal": "ZZ-COW-2", "yield_kg": 4}], 10)
		self.assertTrue(got.get("ok"), got.get("error"))
		rec = frappe.get_doc("Milk Recording", got["name"])
		self.assertEqual((rec.net_yield_kg, rec.colostrum_kg, rec.milk_revenue, rec.cows_milked), (0, 10, 0, 2))
		se = frappe.get_doc("Stock Entry", rec.stock_entry)
		self.assertEqual(se.custom_milk_tag, "Colostrum milking")
		self.assertEqual(se.custom_milk_recording, rec.name)
		self.assertEqual(se.stock_entry_type, "Milking - Colostrum")
		self.assertEqual([(r.item_code, r.t_warehouse) for r in se.items], [(self.item, colostrum.warehouse())])
		self.assertIsNone(rec.journal_entry)

	def test_antibiotic_milk_is_held_tagged_and_counted_discarded(self):
		got = self._milk("Antibiotic", ["ZZ-COW-1"], 5)
		self.assertTrue(got.get("ok"), got.get("error"))
		rec = frappe.get_doc("Milk Recording", got["name"])
		self.assertEqual((rec.net_yield_kg, rec.discarded_kg, rec.discard_reason), (0, 5, "Antibiotic withdrawal"))
		se = frappe.get_doc("Stock Entry", rec.stock_entry)
		self.assertEqual(se.custom_milk_tag, "Antibiotic milking")
		self.assertEqual(se.items[0].t_warehouse, colostrum.store_for("Antibiotic"))
		self.assertNotEqual(se.items[0].t_warehouse, frappe.db.get_single_value("Livestock Settings", "custom_milk_target_warehouse"))
		totals = milk_by_herd(today(), today())["purposes"]
		self.assertGreaterEqual(totals["antibiotic_kg"], 5)

	def test_these_milkings_must_name_their_cows(self):
		got = self._milk("Colostrum", [], 5)
		self.assertFalse(got.get("ok"))

	def test_colostrum_is_fed_to_the_calves_picked_and_costed_to_each(self):
		self.assertTrue(self._milk("Colostrum", ["ZZ-COW-1", "ZZ-COW-2"], 10).get("ok"))
		before = flt(get_stock_balance(self.item, colostrum.warehouse(), today()))
		got = feed_calf_milk({"animals": ["ZZ-CALF-1", "ZZ-CALF-2"], "total_qty": 4, "employee": self.employee})
		self.assertTrue(got.get("ok"), got.get("error"))
		self.assertEqual([p["qty"] for p in got["per_animal"]], [2.0, 2.0])
		after = flt(get_stock_balance(self.item, colostrum.warehouse(), today()))
		self.assertAlmostEqual(before - after, 4.0)
		entry = frappe.get_doc("Stock Entry", got["stock_entries"][0])
		self.assertEqual((entry.stock_entry_type, entry.purpose), ("Calf Milk Feeding", "Material Issue"))
		self.assertEqual(len(got["events"]), 2)
		for name, calf in zip(got["events"], ("ZZ-CALF-1", "ZZ-CALF-2")):
			ev = frappe.get_doc("Livestock Event", name)
			self.assertEqual((ev.animal, ev.event_type, ev.stock_entry), (calf, "Feeding", entry.name))
			self.assertEqual(ev.drug_issues[0].qty, 2.0)
		money = animal_finances("ZZ-CALF-1", today(), today())
		self.assertTrue(money.get("ok"), money.get("error"))
		milk = [c for c in money["by_category"] if c["category"] == "Calf milk"]
		self.assertEqual(milk[0]["kind"], "Actual")
		self.assertAlmostEqual(milk[0]["amount"], 2.0 * flt(entry.items[0].valuation_rate or entry.items[0].basic_rate), places=1)

	def test_feeding_more_than_the_store_holds_is_refused(self):
		got = feed_calf_milk({"animals": ["ZZ-CALF-1"], "qty_each": 1e6, "employee": self.employee})
		self.assertFalse(got.get("ok"))
		self.assertEqual(frappe.db.count("Livestock Event", {"animal": "ZZ-CALF-1"}), 0)
