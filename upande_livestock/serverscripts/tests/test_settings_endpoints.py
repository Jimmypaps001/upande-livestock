# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The two endpoints behind the Settings page.

Livestock Settings is a Single with fifty editable scalars and a handful of
child tables. Until now nothing read it whole: the handset asked for one field at a
time through `frappe.client.get_single_value`, which is fine for the two or
three values a screen needs and absurd for a settings page.

What is worth testing here is not that a dict comes back. It is the two ways a
settings endpoint goes wrong:

* it writes whatever fieldname it is handed onto the Single, so `payload` picks
  the column instead of the caller, and
* it reads a permission it never checked, so anyone who can open the app can
  change how the whole farm behaves.

Both have a test below, and both were watched to fail against a naive
implementation before the real one was written.
"""

import frappe
from frappe.tests import IntegrationTestCase

from upande_livestock.serverscripts.common.farm_modules import setting_shown
from upande_livestock.serverscripts.settings.livestock_settings import livestock_settings
from upande_livestock.serverscripts.settings.save_livestock_settings import save_livestock_settings

DOCTYPE = "Livestock Settings"
LAYOUT = {"Tab Break", "Section Break", "Column Break"}
TABLES = {"Table", "Table MultiSelect"}
# Decoration with no stored value (e.g. the Stock tab's `stock_rules_note`).
DISPLAY = {"HTML", "Heading", "Button", "Image"}


def _scalar_fieldnames():
	"""Read off the doctype, never a hand-kept list — a field added to the
	DocType and forgotten by the endpoint is exactly what this catches."""
	return {
		df.fieldname
		for df in frappe.get_meta(DOCTYPE).fields
		if df.fieldtype not in LAYOUT and df.fieldtype not in TABLES and df.fieldtype not in DISPLAY
		# The Daily Report tab has its own card and endpoints (settings/daily_report.py).
		and not df.fieldname.startswith("daily_report_")
		# FARM-TYPE: the other farm type's fields are not laid out (common/farm_modules).
		and setting_shown(df.fieldname)
	}


class TestLivestockSettingsEndpoints(IntegrationTestCase):
	def test_the_read_endpoint_returns_every_scalar_field(self):
		result = livestock_settings()
		self.assertNotIn("error", result)

		laid_out = {
			field["fieldname"]
			for tab in result["tabs"]
			for section in tab["sections"]
			for field in section["fields"]
		}
		self.assertEqual(sorted(_scalar_fieldnames() - laid_out), [], "scalars the page would never show")
		self.assertEqual(
			sorted(_scalar_fieldnames() - set(result["values"])),
			[],
			"scalars with no value in the payload",
		)

	def test_the_read_endpoint_carries_the_child_table_rows(self):
		"""The grids are read-only on the page, which is only honest if the page
		can actually show what is in them."""
		result = livestock_settings()
		tables = {t["fieldname"]: t for t in result["tables"]}
		self.assertEqual(
			sorted(tables),
			[
				"appreciation_matrix",
				"bought_in_concentrates",
				"calf_herds",
				"custom_company_cost_centers",
				"feed_source_warehouses",
				"growth_ladder",
				"heifer_herds",
				"in_calf_herds",
				"milking_herds",
			],
		)
		for table in tables.values():
			self.assertIn("rows", table)
			self.assertTrue(table["columns"], f"{table['fieldname']} has no columns to show")

	def test_the_stock_rules_note_is_display_only(self):
		"""An HTML field holds no value: it is neither offered as a control nor
		writable. The rules it points to live on each Livestock Event Type."""
		from upande_livestock.serverscripts.settings._shared import editable_fieldnames

		self.assertEqual(frappe.get_meta(DOCTYPE).get_field("stock_rules_note").fieldtype, "HTML")
		self.assertNotIn("stock_rules_note", editable_fieldnames())
		self.assertNotIn("stock_rules_note", livestock_settings()["values"])

	def test_an_unknown_fieldname_is_refused(self):
		"""A dict handed straight to set_value would write this. It must not."""
		before = frappe.db.sql(
			"select count(*) from `tabSingles` where doctype=%s and field=%s",
			(DOCTYPE, "not_a_real_setting"),
		)[0][0]
		result = save_livestock_settings({"not_a_real_setting": "anything"})
		self.assertIn("error", result)
		self.assertIn("not_a_real_setting", result["error"])
		after = frappe.db.sql(
			"select count(*) from `tabSingles` where doctype=%s and field=%s",
			(DOCTYPE, "not_a_real_setting"),
		)[0][0]
		self.assertEqual(before, after, "the unknown field was written anyway")

	def test_a_user_who_may_not_write_the_settings_is_refused(self):
		"""A farm worker can open the app. That must not be the same thing as
		being able to change the gestation period for the whole herd."""
		email = "settings-guard-test@example.com"
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Settings Guard",
					"send_welcome_email": 0,
				}
			)
			user.insert(ignore_permissions=True)
			user.add_roles("Livestock Attendant")

		frappe.set_user(email)
		try:
			result = save_livestock_settings({"heat_cycle_days": 22})
			self.assertIn("error", result)
			self.assertIn("not permitted", result["error"].lower())
		finally:
			frappe.set_user("Administrator")

		self.assertNotEqual(
			frappe.db.get_single_value(DOCTYPE, "heat_cycle_days"), 22, "the refusal did not hold"
		)

	def test_a_saved_value_round_trips(self):
		field = "min_hoof_trimming_interval_days"
		original = livestock_settings()["values"][field]
		try:
			result = save_livestock_settings({field: 91})
			self.assertNotIn("error", result)
			self.assertEqual(result["changed"][field]["to"], 91)
			self.assertEqual(livestock_settings()["values"][field], 91)
		finally:
			save_livestock_settings({field: original})
		self.assertEqual(livestock_settings()["values"][field], original)

	def test_a_zero_is_refused_where_zero_is_not_a_configuration(self):
		"""`repair_zeroed_age_interval_settings` exists because this already
		happened once: a stored 0 reads back as 'rule off'."""
		result = save_livestock_settings({"gestation_period_days": 0})
		self.assertIn("error", result)
		self.assertIn("0", result["error"])
		self.assertNotEqual(frappe.db.get_single_value(DOCTYPE, "gestation_period_days"), 0)

	def test_a_link_that_names_nothing_is_refused(self):
		"""These fields post stock and journal entries. A warehouse that does not
		exist is not a typo the operator finds out about later."""
		result = save_livestock_settings({"custom_milk_target_warehouse": "No Such Warehouse - ZZ"})
		self.assertIn("error", result)
		self.assertIn("No Such Warehouse - ZZ", result["error"])


def _user_with_role(email, role):
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Settings Test", "send_welcome_email": 0}
		)
		user.insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.add_roles(role)
	return email


class TestLivestockSettingsTabsAndPermissions(IntegrationTestCase):
	def test_every_area_has_its_own_tab(self):
		# The dairy layout: a beef site shows fewer tabs (test_farm_modules).
		from upande_livestock.serverscripts.tests.test_farm_modules import farm

		with farm(True):
			labels = [tab["label"] for tab in livestock_settings()["tabs"]]
		for wanted in (
			"Breeding",
			"Health",
			"Feeding",
			"Milking & Quality",
			"Stock",
			"Assets & Appreciation",
			"Accounts & Insurance",
			"Bulls",
			"Notifications",
			"Mobile",
		):
			self.assertIn(wanted, labels)

	def test_every_meta_field_is_in_the_layout(self):
		doc = livestock_settings()
		in_layout = {f["fieldname"] for t in doc["tabs"] for s in t["sections"] for f in s["fields"]}
		in_layout |= {n for t in doc["tabs"] for s in t["sections"] for n in s["tables"]}
		meta = {
			df.fieldname
			for df in frappe.get_meta(DOCTYPE).fields
			if df.fieldtype not in LAYOUT and df.fieldtype not in DISPLAY
			# The Daily Report fields have their own card (settings/daily_report.py).
			and not df.fieldname.startswith("daily_report_")
			# FARM-TYPE: the other farm type's fields are left out (common/farm_modules).
			and setting_shown(df.fieldname)
		}
		self.assertEqual(meta - in_layout, set())

	def test_an_accounts_manager_may_save_only_the_accounts_tab(self):
		email = _user_with_role("settings-accounts-test@example.com", "Accounts Manager")
		original = frappe.db.get_single_value(DOCTYPE, "custom_default_payout_percent")
		frappe.set_user(email)
		try:
			doc = livestock_settings()
			self.assertFalse(doc["can_write"])
			self.assertIn("custom_insurance_receivable_account", doc["writable"])
			self.assertNotIn("heat_cycle_days", doc["writable"])

			refused = save_livestock_settings({"heat_cycle_days": 23})
			self.assertIn("not permitted", refused.get("error", "").lower())

			allowed = save_livestock_settings({"custom_default_payout_percent": 50})
			self.assertNotIn("error", allowed)
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_single_value(DOCTYPE, "custom_default_payout_percent", original)

	def test_a_mixed_save_with_one_refused_field_writes_nothing(self):
		email = _user_with_role("settings-accounts-test@example.com", "Accounts Manager")
		before = frappe.db.get_single_value(DOCTYPE, "custom_default_payout_percent")
		frappe.set_user(email)
		try:
			result = save_livestock_settings({"custom_default_payout_percent": 77, "heat_cycle_days": 23})
			self.assertIn("error", result)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_single_value(DOCTYPE, "custom_default_payout_percent"), before)

	def test_a_list_saves_through_the_same_endpoint(self):
		doc = livestock_settings()
		table = next(t for t in doc["tables"] if t["fieldname"] == "appreciation_matrix")
		original = table["rows"]
		try:
			result = save_livestock_settings(tables={"appreciation_matrix": original})
			self.assertNotIn("error", result)
			self.assertEqual(len(result["tables"]["appreciation_matrix"]["rows"]), len(original))
		finally:
			save_livestock_settings(tables={"appreciation_matrix": original})

	def test_a_table_name_the_doctype_does_not_have_is_refused(self):
		result = save_livestock_settings(tables={"owner": []})
		self.assertIn("error", result)


class TestPrintBranding(IntegrationTestCase):
	"""The Print & branding tab: who sees and changes it, and what a print format gets."""

	# FARM-TYPE: the tab is the dairy layout's (a beef site does not show it).
	def setUp(self):
		from upande_livestock.serverscripts.tests.test_farm_modules import farm

		self._farm = farm(True)
		self._farm.__enter__()

	def tearDown(self):
		self._farm.__exit__(None, None, None)

	def test_the_tab_is_there_for_a_manager_and_hidden_from_others(self):
		self.assertIn("Print & branding", [t["label"] for t in livestock_settings()["tabs"]])
		email = _user_with_role("settings-branding-attendant@example.com", "Livestock Attendant")
		frappe.set_user(email)
		try:
			doc = livestock_settings()
			self.assertNotIn("Print & branding", [t["label"] for t in doc["tabs"]])
			self.assertNotIn("branding_name", doc["values"])
			refused = save_livestock_settings({"branding_name": "Mine"})
			self.assertIn("not permitted", refused.get("error", "").lower())
		finally:
			frappe.set_user("Administrator")

	def test_the_ceo_edits_branding_and_nothing_else(self):
		email = _user_with_role("settings-branding-ceo@example.com", "Livestock CEO")
		original = frappe.db.get_single_value(DOCTYPE, "branding_name")
		frappe.set_user(email)
		try:
			doc = livestock_settings()
			self.assertIn("Print & branding", [t["label"] for t in doc["tabs"]])
			self.assertNotIn("error", save_livestock_settings({"branding_name": "Westwood Dairies"}))
			self.assertIn("not permitted", save_livestock_settings({"heat_cycle_days": 23}).get("error", "").lower())
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_single_value(DOCTYPE, "branding_name", original)

	def test_a_print_format_gets_settings_then_falls_back_to_the_company(self):
		from upande_livestock.serverscripts.common.print_branding import get_print_branding

		keep = {f: frappe.db.get_single_value(DOCTYPE, f) for f in ("branding_name", "branding_address", "branding_footer")}
		try:
			frappe.db.set_single_value(DOCTYPE, "branding_name", "")
			company = frappe.db.get_single_value(DOCTYPE, "custom_default_company") or frappe.db.get_value("Company", {}, "name")
			self.assertEqual(get_print_branding(company).name,
			                 frappe.db.get_value("Company", company, "company_name") or company)
			frappe.db.set_single_value(DOCTYPE, "branding_name", "Westwood Dairies")
			frappe.db.set_single_value(DOCTYPE, "branding_address", "P.O. Box 1\n\nNairobi")
			frappe.db.set_single_value(DOCTYPE, "branding_footer", "PIN A001")
			b = get_print_branding(company)
			self.assertEqual((b.name, b.address_lines, b.footer), ("Westwood Dairies", ["P.O. Box 1", "Nairobi"], "PIN A001"))
		finally:
			for f, v in keep.items():
				frappe.db.set_single_value(DOCTYPE, f, v or "")

	def test_it_is_a_jinja_method_and_the_disposal_form_uses_it(self):
		self.assertIn(
			"upande_livestock.serverscripts.common.print_branding.get_print_branding",
			frappe.get_hooks("jinja").get("methods", []),
		)
		self.assertIn("get_print_branding", frappe.db.get_value("Print Format", "Disposal Approval Form", "html"))

	def test_the_preview_answers_with_a_url_or_a_sample(self):
		from upande_livestock.serverscripts.settings.print_branding_preview import print_branding_preview

		got = print_branding_preview()
		self.assertTrue(got.get("ok"), got)
		self.assertTrue(got.get("url") or got.get("html"))


class TestDailyReportTabIsSkippedOnlyToTheNextTab(IntegrationTestCase):
	"""The Daily Report tab is the card's, but a tab placed after it still shows."""

	def test_a_tab_after_the_daily_report_tab_is_still_laid_out(self):
		from unittest.mock import patch

		from upande_livestock.serverscripts.settings import _shared

		def f(fieldname, fieldtype, label=None):
			return frappe._dict(
				fieldname=fieldname, fieldtype=fieldtype, label=label or fieldname, description=None,
				options=None, default=None, depends_on=None, reqd=0,
			)

		fake = frappe._dict(
			fields=[
				f("tab_a", "Tab Break", "A"),
				f("sec_a", "Section Break", "Sec A"),
				f("alpha", "Data"),
				f("tab_daily_report", "Tab Break", "Daily Report"),
				f("sb_daily_report", "Section Break", "Report"),
				f("daily_report_enabled", "Check"),
				f("inside_report_tab", "Data"),
				f("tab_after", "Tab Break", "After"),
				f("sec_after", "Section Break", "Sec After"),
				f("omega", "Data"),
			]
		)
		with patch.object(_shared.frappe, "get_meta", return_value=fake):
			tabs = _shared.layout()
		self.assertEqual([t["fieldname"] for t in tabs], ["tab_a", "tab_after"])
		shown = {fd["fieldname"] for t in tabs for s in t["sections"] for fd in s["fields"]}
		self.assertEqual(shown, {"alpha", "omega"})
