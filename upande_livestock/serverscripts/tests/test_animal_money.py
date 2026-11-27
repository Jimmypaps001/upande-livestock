# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The sharing rules behind an animal's finances, to the cent.

Pure folds (common/animal_money) so no site data is involved: milk income shared
by the cows milked, a herd's cost shared by its head count, an animal's own cost
kept whole, and each figure tagged Derived or Actual.
"""

import unittest

from upande_livestock.serverscripts.common import animal_money as m
from upande_livestock.serverscripts.milking.milk_dashboard import compare, session_of, session_split

DAYS = ["2026-11-01", "2026-11-02"]


class TestIncome(unittest.TestCase):
	def test_a_recording_is_shared_equally_by_cows_milked(self):
		lines = m.income_lines([
			{"name": "M1", "recording_date": "2026-11-01", "milk_revenue": 3000, "net_yield_kg": 60, "cows_milked": 30},
			{"name": "M2", "recording_date": "2026-11-01", "milk_revenue": 2400, "net_yield_kg": 48, "cows_milked": 24},
		])
		self.assertEqual([round(l["amount"], 2) for l in lines], [100.0, 100.0])
		self.assertEqual([round(l["milk_kg"], 2) for l in lines], [2.0, 2.0])
		self.assertTrue(all(l["kind"] == m.DERIVED for l in lines))

	def test_a_recording_with_no_cows_counted_pays_nobody(self):
		self.assertEqual(m.income_lines([{"recording_date": "2026-11-01", "milk_revenue": 900, "cows_milked": 0}]), [])

	def test_an_animal_that_is_not_milked_earns_nothing(self):
		rec = [{"recording_date": "2026-11-01", "milk_revenue": 900, "net_yield_kg": 9, "cows_milked": 3}]
		self.assertEqual(m.income_lines(rec, cows_in_herd_milked=False), [])


def _event(name, animal="", date="2026-11-01", kind="Feeding", entry="SE1"):
	return {"name": name, "event_type": kind, "event_date": date, "animal": animal, "stock_entry": entry}


class TestCosts(unittest.TestCase):
	ENTRIES = {
		"SE1": {"name": "SE1", "stock_entry_type": "Animal Feeding", "total_outgoing_value": 1000},
		"SE2": {"name": "SE2", "stock_entry_type": "Calf Milk Feeding", "total_outgoing_value": 90},
		"SE3": {"name": "SE3", "stock_entry_type": "Livestock Vaccination", "total_outgoing_value": 600},
	}

	def _lines(self, events, drugs=None, rates=None, per=None, heads=40):
		return m.cost_lines(events, self.ENTRIES, rates or {}, drugs or {}, per or {}, heads, "Calf Milk Feeding")

	def test_a_herd_level_cost_is_shared_by_head_count_and_called_derived(self):
		(line,) = self._lines([_event("E1")])
		self.assertAlmostEqual(line["amount"], 25.0)
		self.assertEqual((line["kind"], line["category"]), (m.DERIVED, "Feed"))

	def test_an_animals_own_cost_is_whole_and_called_actual(self):
		(line,) = self._lines([_event("E2", animal="A1", kind="Vaccination", entry="SE3")], per={"SE3": 1})
		self.assertAlmostEqual(line["amount"], 600.0)
		self.assertEqual(line["kind"], m.ACTUAL)

	def test_a_calfs_milk_is_her_quantity_at_the_issues_rate(self):
		# 3 calves drank 2, 3 and 4 kg of milk valued at 10 a kg: 90 in all.
		events = [_event(f"E{i}", animal=f"C{i}", kind="Feeding", entry="SE2") for i in (1, 2, 3)]
		drugs = {f"E{i}": [{"item_code": "COL", "qty": q}] for i, q in zip((1, 2, 3), (2, 3, 4))}
		lines = self._lines(events, drugs, rates={("SE2", "COL"): 10.0}, per={"SE2": 3})
		self.assertEqual([round(l["amount"], 2) for l in lines], [20.0, 30.0, 40.0])
		self.assertEqual({l["category"] for l in lines}, {"Calf milk"})
		self.assertEqual(sum(l["amount"] for l in lines), 90.0)

	def test_without_item_rows_events_on_one_issue_split_its_value(self):
		lines = self._lines([_event("E1", "A1", entry="SE3"), _event("E2", "A2", entry="SE3")], per={"SE3": 2})
		self.assertEqual([l["amount"] for l in lines], [300.0, 300.0])

	def test_an_event_whose_issue_is_not_posted_costs_nothing(self):
		self.assertEqual(self._lines([_event("E9", entry="SE-GONE")]), [])


class TestFold(unittest.TestCase):
	def test_totals_per_day_and_category(self):
		income = m.income_lines([{"recording_date": DAYS[0], "milk_revenue": 600, "net_yield_kg": 12, "cows_milked": 6}])
		costs = [
			{"date": DAYS[0], "amount": 25.0, "kind": m.DERIVED, "category": "Feed"},
			{"date": DAYS[1], "amount": 60.0, "kind": m.ACTUAL, "category": "Vaccination"},
		]
		f = m.fold(income, costs, DAYS)
		self.assertEqual(f["totals"]["income"], 100.0)
		self.assertEqual(f["totals"]["cost"], 85.0)
		self.assertEqual(f["totals"]["net"], 15.0)
		self.assertEqual((f["totals"]["actual_cost"], f["totals"]["derived_cost"]), (60.0, 25.0))
		self.assertEqual(f["totals"]["cost_per_day"], 42.5)
		self.assertEqual(f["by_day"][0]["milk_kg"], 2.0)
		self.assertEqual(f["by_category"][0]["category"], "Vaccination")

	def test_lines_outside_the_period_do_not_count_in_the_days(self):
		f = m.fold([], [{"date": "2026-12-31", "amount": 5.0, "kind": m.ACTUAL, "category": "X"}], DAYS)
		self.assertEqual([d["cost"] for d in f["by_day"]], [0.0, 0.0])


class TestMilkDashboardFolds(unittest.TestCase):
	def test_sessions(self):
		self.assertEqual([session_of(t) for t in ("05:30:00", "13:00:00", "17:00:00")], ["morning", "afternoon", "evening"])

	def test_session_split_shares_and_best_session(self):
		rows = [
			{"recording_date": DAYS[0], "milking_time": "05:00:00", "net_yield_kg": 120, "cows_milked": 30},
			{"recording_date": DAYS[0], "milking_time": "16:00:00", "net_yield_kg": 90, "cows_milked": 30},
			# colostrum is not saleable and is left out of the split
			{"recording_date": DAYS[0], "milking_time": "06:00:00", "net_yield_kg": 0, "colostrum_kg": 20,
			 "cows_milked": 2, "milk_purpose": "Colostrum"},
		]
		out = session_split(rows, DAYS)
		by = {s["key"]: s for s in out["sessions"]}
		self.assertEqual(by["morning"]["total_kg"], 120.0)
		self.assertAlmostEqual(by["morning"]["share_pct"], 57.1, places=1)
		self.assertEqual(by["morning"]["per_cow_kg"], 4.0)
		self.assertEqual(out["best"], "morning")

	def test_period_against_period(self):
		cur = [{"recording_date": DAYS[0], "net_yield_kg": 150}]
		prev = [{"recording_date": "2026-10-31", "net_yield_kg": 100}]
		c = compare(cur, prev, DAYS, ["2026-10-31", "2026-11-01"])
		self.assertEqual((c["current_total"], c["previous_total"], c["change_pct"]), (150.0, 100.0, 50.0))
