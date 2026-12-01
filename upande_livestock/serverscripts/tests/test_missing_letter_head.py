import frappe
from frappe.tests import IntegrationTestCase

from upande_livestock.serverscripts.common.missing_letter_head import clear_missing_letter_head


class TestMissingLetterHead(IntegrationTestCase):
	def test_a_deleted_letter_head_is_dropped(self):
		doc = frappe.new_doc("Journal Entry")
		doc.letter_head = "No Such Letter Head 9f3"
		clear_missing_letter_head(doc)
		self.assertIsNone(doc.letter_head)

	def test_an_existing_letter_head_is_kept(self):
		name = frappe.get_all("Letter Head", pluck="name", limit=1)
		if not name:
			self.skipTest("no Letter Head on this site")
		doc = frappe.new_doc("Journal Entry")
		doc.letter_head = name[0]
		clear_missing_letter_head(doc)
		self.assertEqual(doc.letter_head, name[0])

	def test_company_default_is_covered(self):
		doc = frappe.new_doc("Company")
		doc.default_letter_head = "No Such Letter Head 9f3"
		clear_missing_letter_head(doc)
		self.assertIsNone(doc.default_letter_head)

	def test_the_hook_is_registered(self):
		hooks = frappe.get_hooks("doc_events").get("*", {}).get("before_validate", [])
		self.assertIn("upande_livestock.serverscripts.common.missing_letter_head.clear_missing_letter_head", hooks)
