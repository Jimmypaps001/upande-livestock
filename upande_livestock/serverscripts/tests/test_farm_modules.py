# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""FARM-TYPE: one app, two farms. A dairy site and a beef site each keep only
their own screens, settings and event types in view; shared ones and insurance
stay on both.

The farm type is read from `patches._farm_type.is_dairy_site`; each case pins it
to dairy or beef for its own duration, so the suite says the same thing on
Kaitet (dairy) and on Mutara (beef).
"""

from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from upande_livestock.serverscripts.common import event_types, farm_modules
from upande_livestock.serverscripts.common.capabilities import capabilities
from upande_livestock.serverscripts.settings._shared import layout
from upande_livestock.serverscripts.settings.stock_rules import rule_rows


@contextmanager
def farm(dairy):
	farm_modules.forget()
	event_types.forget()
	with patch("upande_livestock.patches._farm_type.is_dairy_site", return_value=dairy):
		try:
			yield
		finally:
			farm_modules.forget()
			event_types.forget()


def _fields():
	return {
		name
		for tab in layout()
		for section in tab["sections"]
		for name in [f["fieldname"] for f in section["fields"]] + list(section["tables"])
	}


class TestFarmModules(IntegrationTestCase):
	def test_the_can_map_carries_one_flag_per_farm_module(self):
		with farm(True):
			c = capabilities()
			self.assertTrue(c["dairy"])
			self.assertFalse(c["beef"])
		with farm(False):
			c = capabilities()
			self.assertFalse(c["dairy"])
			self.assertTrue(c["beef"])

	def test_a_beef_farm_sees_no_dairy_setting_and_a_dairy_farm_no_beef_one(self):
		with farm(False):
			shown = _fields()
		self.assertFalse(shown & farm_modules.DAIRY_SETTINGS)
		self.assertIn("calf_separation_age_days", shown)
		self.assertIn("labour_rate_herders", shown)
		with farm(True):
			shown = _fields()
		self.assertFalse(shown & farm_modules.BEEF_SETTINGS)
		self.assertIn("milking_herds", shown)
		self.assertIn("custom_milk_item", shown)

	def test_insurance_and_shared_settings_show_on_both_farms(self):
		shared = {
			"custom_insurance_receivable_account", "custom_insurance_income_account",
			"custom_default_payout_percent", "sale_waits_for", "sale_invoice_alert_roles",
			"gestation_period_days", "custom_backdating_open", "calving_alert_lead_days",
			"custom_colostrum_warehouse", "feed_source_warehouses",
			# the CEO culling chain both farms run
			"custom_sale_taxes_template", "branding_name", "branding_logo", "branding_letter_head",
		}
		for dairy in (True, False):
			with farm(dairy):
				self.assertEqual(shared - _fields(), set(), f"dairy={dairy}")

	def test_no_empty_tab_or_section_is_left_behind(self):
		for dairy in (True, False):
			with farm(dairy):
				for tab in layout():
					self.assertTrue(tab["sections"], tab["fieldname"])
					for section in tab["sections"]:
						self.assertTrue(section["fields"] or section["tables"], section["fieldname"])

	def test_a_beef_farm_does_not_offer_the_dairy_event_types(self):
		with farm(False):
			hidden = set(event_types.hidden_events())
			self.assertTrue(set(farm_modules.DAIRY_EVENT_TYPES) <= hidden)
			self.assertNotIn("Calving", hidden)
			listed = {r["event_type"] for r in rule_rows()}
			self.assertFalse(listed & set(farm_modules.DAIRY_EVENT_TYPES))

	def test_a_dairy_farm_offers_its_event_types(self):
		with farm(True):
			self.assertEqual(event_types.hidden_events(), event_types.disabled_events())
			listed = {r["event_type"] for r in rule_rows()}
			for t in farm_modules.DAIRY_EVENT_TYPES:
				if frappe.db.exists("Livestock Event Type", t):
					self.assertIn(t, listed)

	def test_the_phone_bundle_carries_the_modules(self):
		from upande_livestock.serverscripts.mobile.get_bootstrap_bundle import get_bootstrap_bundle

		for dairy in (True, False):
			with farm(dairy):
				r = get_bootstrap_bundle()
				body = r.get("data", r) if isinstance(r, dict) else r
				self.assertEqual(body["modules"], {"dairy": dairy, "beef": not dairy})
				names = {t["name"] for t in body["event_types"]}
				if not dairy:
					self.assertFalse(names & set(farm_modules.DAIRY_EVENT_TYPES))

	def test_a_beef_farm_reads_no_dairy_heading(self):
		with farm(False):
			labels = [t["label"] for t in layout()] + [s["label"] or "" for t in layout() for s in t["sections"]]
		for word in ("Milk", "Lactation", "Milking", "Steamer", "Dry"):
			self.assertFalse([l for l in labels if word in l], word)
		with farm(True):
			labels = [t["label"] for t in layout()]
		self.assertIn("Milking & Quality", labels)

	def test_a_beef_farm_offers_no_dairy_role(self):
		with farm(False):
			self.assertEqual(farm_modules.off_roles(), frozenset(farm_modules.DAIRY_ROLES))
		with farm(True):
			self.assertEqual(farm_modules.off_roles(), frozenset())
