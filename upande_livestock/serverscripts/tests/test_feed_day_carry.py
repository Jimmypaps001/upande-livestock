# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Day sheet remembers a herd's last day, and prices every line from the store.

A day with no record of its own starts from the herd's most recent recorded day
on the same recipe (per head, scaled to today's head count) and says which day
that was; a saved day is never overwritten; a new recipe starts from the
recipe. Each component is priced at the valuation rate of the store it is
issued from, in its recipe unit, with totals per herd and for the day.

    bench --site mutara.local run-tests --app upande_livestock \
        --module upande_livestock.serverscripts.tests.test_feed_day_carry
"""

import unittest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, today

from upande_livestock.serverscripts.feeding import _engine as feeding
from upande_livestock.serverscripts.feeding import _feed_costs as costs
from upande_livestock.serverscripts.feeding import daily_feed_report as report
from upande_livestock.serverscripts.feeding import feed_actuals as FA
from upande_livestock.serverscripts.tests.carry_over import set_carry_over


def _a_free_herd(*days):
	"""A herd with a recipe and animals and nothing recorded or mixed on `days`."""
	for h in frappe.get_all("Herds", filters=[["bom", "is", "set"]], pluck="name", order_by="name asc"):
		try:
			heads = feeding._herd_bom(h)[2]
		except frappe.ValidationError:
			continue
		if heads <= 0 or len(frappe.get_doc("BOM", frappe.db.get_value("Herds", h, "bom")).items) < 2:
			continue
		if any(FA._is_mixed(h, d) or FA._record_name(h, d) for d in days):
			continue
		return h, heads
	return None, 0


class _EachTestUndone(IntegrationTestCase):
	"""The class only rolls back at its end; each test here undoes its own writes."""

	def setUp(self):
		frappe.db.savepoint("feed_day_carry")
		self.addCleanup(frappe.db.rollback, save_point="feed_day_carry")


class TestDayCarriesForward(_EachTestUndone):
	def setUp(self):
		super().setUp()
		self.past, self.day = add_days(today(), -1), today()
		self.herd, self.heads = _a_free_herd(self.past, self.day)
		if not self.herd:
			raise unittest.SkipTest("no herd with a recipe, animals and an unrecorded yesterday and today")
		# Livestock Settings > feed_day_carry_over on, whatever the site has.
		set_carry_over(self, True)

	def _amend_yesterday(self):
		"""Yesterday: the first line struck off, the second doubled."""
		comps = FA.herd_day(self.herd, self.past)["components"]
		FA.amend_day(
			self.herd,
			self.past,
			[{"item_code": comps[0]["item_code"], "actual_kg": 0}, {"item_code": comps[1]["item_code"], "actual_kg": comps[1]["planned_kg"] * 2}],
		)
		return comps

	def test_a_new_day_starts_from_the_herds_last_amended_day(self):
		comps = self._amend_yesterday()
		day = FA.herd_day(self.herd, self.day)
		self.assertIsNone(day["record"])
		self.assertEqual(day["carried_from"]["date"], str(self.past))
		self.assertTrue(day["amended"])
		self.assertEqual(day["status"], "Amended")
		by = {c["item_code"]: c for c in day["components"]}
		self.assertEqual(by[comps[0]["item_code"]]["actual_kg"], 0)
		self.assertTrue(by[comps[0]["item_code"]]["removed"])
		self.assertAlmostEqual(by[comps[1]["item_code"]]["actual_kg"], comps[1]["planned_kg"] * 2, places=2)
		# the plan is still the recipe
		for line in FA._plan(self.herd)[2]:
			self.assertEqual(by[line["item_code"]]["planned_kg"], line["planned"])

	def test_without_an_earlier_day_the_recipe_loads(self):
		with patch.object(FA, "_carried_from", return_value=None):
			day = FA.herd_day(self.herd, self.day)
		self.assertIsNone(day["carried_from"])
		self.assertFalse(day["amended"])
		self.assertTrue(all(c["actual_kg"] == c["planned_kg"] for c in day["components"]))

	def test_a_saved_day_is_never_overwritten_by_an_earlier_one(self):
		comps = FA.herd_day(self.herd, self.day)["components"]
		FA.amend_day(self.herd, self.day, [{"item_code": comps[0]["item_code"], "actual_kg": 7}])
		self._amend_yesterday()
		day = FA.herd_day(self.herd, self.day)
		self.assertIsNone(day["carried_from"])
		self.assertEqual(day["components"][0]["actual_kg"], 7)

	def test_the_carry_is_per_head_scaled_to_todays_head_count(self):
		comps = self._amend_yesterday()
		frappe.db.set_value(FA.DOCTYPE, FA._record_name(self.herd, self.past), "head_count", self.heads * 2)
		day = FA.herd_day(self.herd, self.day)
		self.assertEqual(day["carried_from"]["head_count"], self.heads * 2)
		second = next(c for c in day["components"] if c["item_code"] == comps[1]["item_code"])
		self.assertAlmostEqual(second["actual_kg"], comps[1]["planned_kg"], places=2)

	def test_a_different_recipe_starts_from_the_recipe(self):
		self._amend_yesterday()
		frappe.db.set_value(FA.DOCTYPE, FA._record_name(self.herd, self.past), "bom", "an older recipe")
		day = FA.herd_day(self.herd, self.day)
		# yesterday is skipped; an older day on the current recipe may still carry
		self.assertNotEqual((day["carried_from"] or {}).get("date"), str(self.past))
		for name in frappe.get_all(FA.DOCTYPE, filters={"herd": self.herd, "date": ["<", self.day]}, pluck="name"):
			frappe.db.set_value(FA.DOCTYPE, name, "bom", "an older recipe")
		day = FA.herd_day(self.herd, self.day)
		self.assertIsNone(day["carried_from"])
		self.assertFalse(day["amended"])

	def test_amending_one_line_keeps_the_rest_of_the_carried_day(self):
		comps = self._amend_yesterday()
		last = comps[-1]
		out = FA.amend_day(self.herd, self.day, [{"item_code": last["item_code"], "actual_kg": 1.5}])
		self.assertTrue(out["record"])
		by = {c["item_code"]: c for c in out["components"]}
		self.assertEqual(by[comps[0]["item_code"]]["actual_kg"], 0)
		if last["item_code"] != comps[1]["item_code"]:
			self.assertAlmostEqual(by[comps[1]["item_code"]]["actual_kg"], comps[1]["planned_kg"] * 2, places=2)
		self.assertEqual(by[last["item_code"]]["actual_kg"], 1.5)

	def test_reset_puts_the_day_back_to_the_recipe_and_it_holds(self):
		self._amend_yesterday()
		out = FA.reset_day(self.herd, self.day)
		self.assertTrue(out["record"])
		self.assertIsNone(out["carried_from"])
		self.assertFalse(out["amended"])
		self.assertTrue(all(c["actual_kg"] == c["planned_kg"] for c in out["components"]))
		# and the next day follows the reset day, not yesterday
		tomorrow = add_days(self.day, 1)
		with patch.object(FA, "_day_of", side_effect=lambda d: frappe.utils.getdate(d)):
			nxt = FA.herd_day(self.herd, tomorrow)
		self.assertEqual(nxt["carried_from"]["date"], str(self.day))
		self.assertFalse(nxt["amended"])

	def test_mixing_a_carried_day_mixes_the_carried_actuals(self):
		comps = self._amend_yesterday()
		seen = {}

		def fake_tuned(herd, lines, base_bom=None):
			seen["lines"] = lines
			return base_bom

		with (
			patch("upande_livestock.serverscripts.feeding._tuned_bom.tuned_bom", side_effect=fake_tuned),
			patch.object(FA.feeding, "manufacture_herd_feed", return_value={"work_order": None}) as mix,
		):
			out = FA.manufacture_day(self.herd, self.day)
		self.assertTrue(mix.call_args.kwargs.get("bom_no"))
		self.assertNotIn(comps[0]["item_code"], [ln["item_code"] for ln in seen["lines"]])
		saved = frappe.get_doc(FA.DOCTYPE, out["record"])
		by = {r.item_code: r for r in saved.items}
		self.assertEqual(flt(by[comps[0]["item_code"]].actual_kg), 0)
		self.assertAlmostEqual(flt(by[comps[1]["item_code"]].actual_kg), comps[1]["planned_kg"] * 2, places=2)

	def test_with_carry_over_off_every_day_loads_the_recipe(self):
		self._amend_yesterday()
		set_carry_over(self, False)
		self.assertFalse(FA.carry_over_on())
		day = FA.herd_day(self.herd, self.day)
		self.assertIsNone(day["carried_from"])
		self.assertFalse(day["amended"])
		for c in day["components"]:
			self.assertEqual(c["actual_kg"], c["planned_kg"])

	def test_an_unset_switch_carries(self):
		with patch("upande_livestock.serverscripts.common.timings.read_setting", return_value=None):
			self.assertTrue(FA.carry_over_on())

	def test_the_daily_report_does_not_carry(self):
		self._amend_yesterday()
		self.assertIsNone(FA.herd_day(self.herd, self.day, carry=False)["carried_from"])
		self.assertIsNone(report._fed_day(self.herd, self.day))


class TestDayCosting(_EachTestUndone):
	def setUp(self):
		super().setUp()
		self.herd, self.heads = _a_free_herd(today())
		if not self.herd:
			raise unittest.SkipTest("no herd with a recipe and animals")
		self.comp = FA.herd_day(self.herd)["components"][0]

	def test_the_rate_is_the_stores_valuation_rate(self):
		row = frappe.db.get_value("Bin", {"item_code": self.comp["item_code"]}, ["name", "warehouse"], as_dict=True)
		if not row:
			self.skipTest("the item has no bin")
		bin_name, wh = row.name, row.warehouse
		frappe.db.set_value("Bin", bin_name, "valuation_rate", 123.5)
		self.assertEqual(costs.store_rate(self.comp["item_code"], wh), 123.5)

	def test_an_empty_store_falls_back_to_the_items_latest_rate(self):
		item = self.comp["item_code"]
		with patch.object(costs, "latest_ledger_rate", return_value=77.0):
			self.assertEqual(costs.store_rate(item, "no such store"), 77.0)
		with patch.object(costs, "latest_ledger_rate", return_value=0.0):
			frappe.db.set_value("Item", item, "valuation_rate", 41)
			self.assertEqual(costs.store_rate(item, "no such store"), 41)
			frappe.db.set_value("Item", item, "valuation_rate", 0)
			self.assertIsNone(costs.store_rate(item, None))

	def test_each_line_costs_its_qty_times_the_rate_in_its_recipe_unit(self):
		comps = [dict(c) for c in FA.herd_day(self.herd)["components"]]
		with (
			patch.object(costs, "store_rate", return_value=10.0),
			patch.object(costs, "recipe_unit_factor", side_effect=lambda item, uom: 0.5),
		):
			total, unpriced = costs.price_components(comps)
		self.assertEqual(unpriced, 0)
		for c in comps:
			self.assertEqual(c["unit_rate"], 5.0)
			self.assertAlmostEqual(c["cost"], flt(c["actual_kg"] * 5.0, 2), places=2)
		self.assertAlmostEqual(total, sum(c["cost"] for c in comps), places=2)

	def test_an_unknown_rate_is_not_free(self):
		comps = [dict(c) for c in FA.herd_day(self.herd)["components"]]
		with patch.object(costs, "store_rate", return_value=None):
			total, unpriced = costs.price_components(comps)
		self.assertEqual(total, 0)
		self.assertTrue(all(c["unit_rate"] is None and c["cost"] is None for c in comps))
		self.assertEqual(unpriced, sum(1 for c in comps if c["actual_kg"] > 0))

	def test_a_mixed_day_is_priced_from_the_store_its_transfer_used(self):
		se = frappe.db.get_value(
			"Stock Entry Detail",
			{"item_code": self.comp["item_code"], "s_warehouse": ["is", "set"], "parenttype": "Stock Entry"},
			["parent", "s_warehouse"],
			as_dict=True,
		)
		if not se:
			self.skipTest("no stock entry has taken this item out of a store")
		comps = [dict(self.comp)]
		costs.price_components(comps, {"transfer_stock_entry": se.parent})
		self.assertEqual(comps[0]["warehouse"], se.s_warehouse)

	def test_the_program_carries_totals_and_the_currency(self):
		out = FA.day_program(today(), self.herd, costs=True)
		self.assertTrue(out["costs"])
		self.assertTrue(out["currency"])
		h = out["herds"][0]
		self.assertIn("unit_rate", h["components"][0])
		self.assertAlmostEqual(h["total_cost"], sum(c["cost"] or 0 for c in h["components"]), places=2)
		self.assertAlmostEqual(out["total_cost"], sum(x["total_cost"] for x in out["herds"]), places=2)

	def test_without_costs_no_money_is_sent(self):
		out = FA.day_program(today(), self.herd)
		self.assertFalse(out["costs"])
		self.assertNotIn("currency", out)
		self.assertNotIn("unit_rate", out["herds"][0]["components"][0])

	def test_a_user_who_cannot_read_items_gets_no_costs(self):
		with patch.object(costs.frappe, "has_permission", return_value=False):
			self.assertFalse(costs.can_see_costs())
