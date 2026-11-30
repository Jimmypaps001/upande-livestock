# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The `can` map the desk boots with, asked as people holding one role each.

The page leaves out what a user cannot use, so this map must say what the
server's own guards would say. Each case signs in as a user holding ONLY the
named role (no System Manager, which passes everything) and checks the map.
"""

import frappe
from frappe.tests import IntegrationTestCase

from upande_livestock.serverscripts.common.capabilities import capabilities

USERS = {
	"manager": ("zz-cap-manager@example.com", "Livestock Manager"),
	"attendant": ("zz-cap-attendant@example.com", "Livestock Attendant"),
	"quality": ("zz-cap-quality@example.com", "Livestock Quality"),
	"accounts": ("zz-cap-accounts@example.com", "Accounts Manager"),
	"vet": ("zz-cap-vet@example.com", "Livestock Vet"),
	"accountant": ("zz-cap-accountant@example.com", "Livestock Accountant"),
}


def _make(email, role):
	if not frappe.db.exists("User", email):
		frappe.get_doc({
			"doctype": "User", "email": email, "first_name": email.split("@")[0],
			"send_welcome_email": 0, "user_type": "System User",
		}).insert(ignore_permissions=True)
	doc = frappe.get_doc("User", email)
	doc.roles = []
	doc.append("roles", {"role": role})
	doc.save(ignore_permissions=True)
	frappe.db.commit()


def _as(key):
	frappe.set_user(USERS[key][0])
	frappe.clear_cache(user=USERS[key][0])
	try:
		return capabilities()
	finally:
		frappe.set_user("Administrator")


class TestCapabilities(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, role in USERS.values():
			_make(email, role)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for email, _ in USERS.values():
			try:
				frappe.delete_doc("User", email, force=True, ignore_permissions=True)
			except Exception:
				frappe.clear_last_message()
		frappe.db.commit()
		super().tearDownClass()

	def test_a_manager_may_do_everything_the_desk_offers(self):
		c = _as("manager")
		for flag in ("stock", "post_draft", "override_feed", "appreciate", "cull_manager"):
			self.assertTrue(c[flag], flag)
		self.assertTrue(c["create"]["Livestock Disposal"])
		self.assertTrue(c["write"]["Livestock Settings"])
		# Not Accounts' and not the vet's to sign.
		self.assertFalse(c["insure"])
		self.assertFalse(c["cover"])  # reads cover only: the Livestock Accountant enters it
		self.assertFalse(c["accounts"])
		self.assertFalse(c["cull_vet"])
		self.assertFalse(c["cull_claim"])  # the insurance claim is the Livestock Accountant's
		self.assertFalse(c["operator"])
		self.assertTrue(c["quality"])
		self.assertTrue(c["manage_sires"])

	def test_an_attendant_records_but_does_not_stock_cull_or_override(self):
		c = _as("attendant")
		self.assertTrue(c["create"]["Livestock Event"])
		self.assertTrue(c["read"]["Animal"])
		for flag in ("stock", "post_draft", "override_feed", "insure", "cover", "accounts", "appreciate",
			"cull_vet", "cull_manager", "cull_claim", "finances"):
			self.assertFalse(c[flag], flag)
		self.assertFalse(c["manage_sires"])  # the bulls list is the manager's
		self.assertFalse(c["quality"])  # the Quality pages are the lab's and the manager's
		self.assertFalse(c["create"]["Milk Quality Test"])
		self.assertFalse(c["create"]["Milk Recording"])
		self.assertFalse(c["read"]["Livestock Disposal"])
		self.assertFalse(c["write"]["Livestock Settings"])

	def test_the_lab_files_quality_and_sees_no_herd(self):
		c = _as("quality")
		self.assertTrue(c["read"]["Milk Quality Test"])
		self.assertTrue(c["create"]["Milk Quality Test"])
		self.assertTrue(c["quality"])
		self.assertFalse(c["read"]["Animal"])
		self.assertFalse(c["read"]["Livestock Settings"])
		self.assertFalse(c["stock"])

	def test_accounts_manager_insures_and_changes_the_accounts_not_the_herd(self):
		c = _as("accounts")
		self.assertFalse(c["insure"])  # cover is the Livestock Accountant's
		self.assertFalse(c["cover"])
		self.assertTrue(c["accounts"])
		self.assertTrue(c["read"]["Livestock Settings"])
		self.assertFalse(c["write"]["Livestock Settings"])  # the accounts tab is per-field (settings._shared)
		self.assertFalse(c["read"]["Animal"])
		self.assertFalse(c["stock"])
		self.assertFalse(c["create"]["Livestock Event"])

	def test_the_livestock_accountant_enters_cover_and_reads_the_animals(self):
		c = _as("accountant")
		self.assertTrue(c["insure"])
		self.assertTrue(c["cover"])
		self.assertTrue(c["cull_claim"])
		self.assertTrue(c["read"]["Animal"])
		self.assertTrue(c["read"]["Livestock Disposal"])  # to see the claims (patch: accountant_reads_claim_cases)
		self.assertFalse(c["write"]["Livestock Disposal"])
		self.assertFalse(c["create"]["Livestock Event"])
		self.assertFalse(c["stock"])
		self.assertTrue(c["finances"])  # Finances + milk chart by role, without Stock Entry access
		self.assertFalse(c["read"].get("Stock Entry", False))

	def test_a_vet_signs_the_verdict_and_nothing_else_on_a_departure(self):
		c = _as("vet")
		self.assertTrue(c["cull_vet"])
		self.assertTrue(c["write"]["Livestock Disposal"])
		self.assertFalse(c["cull_manager"])
		self.assertFalse(c["create"]["Livestock Disposal"])
		self.assertFalse(c["stock"])
		self.assertFalse(c["override_feed"])

	def test_the_map_is_what_the_page_reads(self):
		"""Every key the SPA's Capabilities type names is in the map."""
		c = _as("manager")
		for key in ("read", "create", "write", "stock", "post_draft", "override_feed", "insure", "cover",
			"accounts", "finances", "appreciate", "cull_vet", "cull_manager", "cull_claim", "quality", "manage_sires", "operator"):
			self.assertIn(key, c)

	def test_the_phone_gets_the_same_map_with_its_roles(self):
		"""posting_day (the light call the phone makes on waking) carries the map."""
		from upande_livestock.serverscripts.settings.posting_day import posting_day

		frappe.set_user(USERS["attendant"][0])
		frappe.clear_cache(user=USERS["attendant"][0])
		try:
			out = posting_day()
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(out["ok"], out)
		self.assertIn("can", out)
		self.assertFalse(out["can"]["create"]["Milk Recording"])
		self.assertTrue(out["can"]["create"]["Livestock Event"])
		self.assertFalse(out["can"]["quality"])


class TestFinancesRoleGate(IntegrationTestCase):
	"""The Livestock Accountant reads an animal's finances and milk chart by role, not by Stock Entry."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, role in USERS.values():
			_make(email, role)

	def _call(self, key, fn):
		frappe.set_user(USERS[key][0])
		frappe.clear_cache(user=USERS[key][0])
		try:
			animal = frappe.db.get_value("Animal", {"disabled": 0}, "name")
			return fn(animal=animal)
		finally:
			frappe.set_user("Administrator")

	def test_the_accountant_gets_finances_and_the_milk_chart(self):
		from upande_livestock.serverscripts.animals.animal_finances import animal_finances
		from upande_livestock.serverscripts.animals.animal_milk_yield import animal_milk_yield

		if not frappe.db.exists("Animal", {"disabled": 0}):
			self.skipTest("no animal on the site")
		self.assertFalse(frappe.has_permission("Stock Entry", "read", user=USERS["accountant"][0]))
		self.assertTrue(self._call("accountant", animal_finances).get("ok"))
		self.assertTrue(self._call("accountant", animal_milk_yield).get("ok"))

	def test_an_attendant_is_still_refused_finances(self):
		from upande_livestock.serverscripts.animals.animal_finances import animal_finances

		if not frappe.db.exists("Animal", {"disabled": 0}):
			self.skipTest("no animal on the site")
		got = self._call("attendant", animal_finances)
		self.assertFalse(got.get("ok"))
