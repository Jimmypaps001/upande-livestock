# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Entering insurance cover through Upande Asset's Insurance Policy, from the desk form."""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from upande_livestock.serverscripts.animals.animal_cover_form import animal_cover_form
from upande_livestock.serverscripts.animals.insurance_overview import insurance_overview
from upande_livestock.serverscripts.animals.save_animal_cover import save_animal_cover
from upande_livestock.serverscripts.common import asset_cover
from upande_livestock.serverscripts.tests.test_calf_asset import CalfAssetCase

PDF = (
	"JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovUHJvZHVjZXIgKHB5cGRmKQo+PgplbmRvYmoKMiAwIG9iago8PAovVHlwZSAvUGFnZXMKL0NvdW50IDEKL0tpZHMgWyA0IDAgUiBdCj4+CmVuZG9iagozIDAgb2JqCjw8Ci9UeXBlIC9DYXRhbG9nCi9QYWdlcyAyIDAgUgo+PgplbmRvYmoKNCAwIG9iago8PAovVHlwZSAvUGFnZQovUmVzb3VyY2VzIDw8Cj4+Ci9NZWRpYUJveCBbIDAuMCAwLjAgMTAwIDEwMCBdCi9QYXJlbnQgMiAwIFIKPj4KZW5kb2JqCnhyZWYKMCA1CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDAxNSAwMDAwMCBuIAowMDAwMDAwMDU0IDAwMDAwIG4gCjAwMDAwMDAxMTMgMDAwMDAgbiAKMDAwMDAwMDE2MiAwMDAwMCBuIAp0cmFpbGVyCjw8Ci9TaXplIDUKL1Jvb3QgMyAwIFIKL0luZm8gMSAwIFIKPj4Kc3RhcnR4cmVmCjI1NgolJUVPRgo="
)


@unittest.skipUnless(asset_cover.available(), "Upande Asset insurance is not installed")
class TestInsuranceCover(CalfAssetCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Insurance Policy Type", "Miscellaneous"):
			raise unittest.SkipTest("no Insurance Policy Type")
		self.policies = []
		self.addCleanup(self.drop_policies)
		self.a = self.calf("ZZ INS CALF A")
		self.b = self.calf("ZZ INS CALF B")
		frappe.db.commit()  # an error answer rolls back; the calves must survive it

	def drop_policies(self):
		frappe.set_user("Administrator")
		for p in self.policies:
			if not frappe.db.exists("Insurance Policy", p):
				continue
			for f in frappe.get_all("File", filters={"attached_to_name": p}, pluck="name"):
				frappe.delete_doc("File", f, force=True, ignore_permissions=True)
			doc = frappe.get_doc("Insurance Policy", p)
			if doc.docstatus == 1:
				doc.cancel()
			frappe.delete_doc("Insurance Policy", p, force=True, ignore_permissions=True)
		if frappe.db.exists("Supplier", "ZZ Test Insurer"):
			frappe.delete_doc("Supplier", "ZZ Test Insurer", force=True, ignore_permissions=True)
		frappe.db.commit()

	def details(self, **kw):
		d = {"policy_number": "ZZ-" + frappe.generate_hash(length=6), "insurer": "ZZ Test Insurer",
		     "start": add_days(today(), -5), "end": add_days(today(), 300), "sum_insured": 80000,
		     "premium": 4000, "deductible": 500, "notes": "theft and death",
		     "file": {"name": "policy.pdf", "content": PDF}}
		d.update(kw)
		return d

	def test_one_policy_covers_two_animals_with_a_private_attachment(self):
		r = save_animal_cover({"animals": [self.a, self.b], **self.details()})
		self.assertTrue(r.get("ok"), r)
		self.policies.append(r["policy"])
		doc = frappe.get_doc("Insurance Policy", r["policy"])
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(len(doc.insured_assets), 2)
		self.assertEqual(doc.insured_assets[0].sum_insured, 80000)
		self.assertEqual(doc.basic_premium, 4000)
		self.assertEqual(doc.excess_value, 500)
		self.assertEqual(doc.cover_description, "theft and death")
		f = frappe.get_all("File", filters={"attached_to_doctype": "Insurance Policy",
		                                    "attached_to_name": doc.name}, fields=["is_private", "file_url"])
		self.assertEqual(len(f), 1)
		self.assertEqual(f[0].is_private, 1)
		self.assertTrue(f[0].file_url.startswith("/private/files/"))
		self.assertEqual(asset_cover.cover_for_animal(self.a)["state"], "insured")
		self.assertEqual(asset_cover.covers_for_animals([self.a])[self.a], "insured")

	def test_form_and_edit_round_trip(self):
		r = save_animal_cover({"animals": [self.a], **self.details()})
		self.policies.append(r["policy"])
		form = animal_cover_form({"animal": self.a})
		self.assertEqual(form["current"]["policy"], r["policy"])
		self.assertEqual(form["current"]["document"]["kind"], "pdf")
		e = save_animal_cover({"policy": r["policy"], "animal": self.a, "notes": "changed",
		                       "sum_insured": 90000, "premium": 5000})
		self.assertTrue(e.get("ok"), e)
		cur = animal_cover_form({"animal": self.a})["current"]
		self.assertEqual(cur["notes"], "changed")
		self.assertEqual(cur["sumInsured"], 90000)
		self.assertEqual(cur["premium"], 5000)

	def test_bad_inputs_are_refused_with_a_message(self):
		r = save_animal_cover({"animals": [self.a], **self.details(file={"name": "x.exe", "content": PDF})})
		self.assertIn("PDF or an image", r["error"])
		r = save_animal_cover({"animals": [self.a], **self.details(end=add_days(today(), -50))})
		self.assertIn("error", r)
		r = save_animal_cover({"animals": [self.a], **self.details(policy_number="")})
		self.assertIn("policy number", r["error"])

	def test_an_insured_animal_cannot_be_covered_twice(self):
		r = save_animal_cover({"animals": [self.a], **self.details()})
		self.policies.append(r["policy"])
		again = save_animal_cover({"animals": [self.a], **self.details()})
		self.assertIn("already under cover", again["error"])

	def test_overview_counts_and_lists_the_animals(self):
		before = insurance_overview()["stats"]
		r = save_animal_cover({"animals": [self.a], **self.details(end=add_days(today(), 10))})
		self.policies.append(r["policy"])
		out = insurance_overview()
		after = out["stats"]
		self.assertEqual(after["insured"], before["insured"] + 1)
		self.assertEqual(after["notInsured"], before["notInsured"] - 1)
		self.assertEqual(after["expiring"], before["expiring"] + 1)
		self.assertEqual(after["premiums"], before["premiums"] + 4000)
		row = next(x for x in out["rows"] if x["id"] == self.a)
		self.assertEqual(row["state"], "expiring")
		self.assertEqual(row["document"]["kind"], "pdf")
		self.assertEqual(next(x for x in out["rows"] if x["id"] == self.b)["state"], "none")

	def test_overview_leaves_out_animals_off_the_farm(self):
		before = insurance_overview()
		frappe.db.set_value("Animal", self.a, "current_herd", "Culled")  # active status, but in the Culled herd
		frappe.db.set_value("Animal", self.b, {"status": "Sold", "disabled": 1})
		out = insurance_overview()
		ids = {x["id"] for x in out["rows"]}
		self.assertNotIn(self.a, ids)
		self.assertNotIn(self.b, ids)
		self.assertEqual(out["stats"]["notInsured"], before["stats"]["notInsured"] - 2)
		self.assertTrue(all(not x["retired"] or x["claims"] or x["policy"] for x in out["rows"]))
		# one that had cover stays, flagged as left the farm
		r = save_animal_cover({"animals": [self.a], **self.details()})
		self.policies.append(r["policy"])
		out = insurance_overview()
		row = next(x for x in out["rows"] if x["id"] == self.a)
		self.assertTrue(row["retired"])
		self.assertEqual(out["stats"]["insured"], before["stats"]["insured"])

	def _as(self, roles):
		user = "zz.insure.role@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Role", "send_welcome_email": 0,
			                "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
		else:
			u = frappe.get_doc("User", user)
			u.roles = []
			for r in roles:
				u.append("roles", {"role": r})
			u.save(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "User", user, force=True, ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

	def test_only_the_accountant_writes_cover_others_read_it(self):
		from upande_livestock.serverscripts.animals.policy_document import policy_document

		r = save_animal_cover({"animals": [self.a], **self.details()})
		self.policies.append(r["policy"])
		doc_id = r["document"]["id"]
		for roles in (["Livestock Manager"], ["Accounts Manager"], ["Livestock CEO"]):
			self._as(roles)
			out = save_animal_cover({"animals": [self.b], **self.details()})
			self.assertIn("Only the Livestock Accountant", out["error"], roles)
			edit = save_animal_cover({"policy": r["policy"], "animal": self.a, "notes": "x"})
			self.assertIn("Only the Livestock Accountant", edit["error"], roles)
			if "Accounts Manager" in roles:  # Accounts cannot read Animal: no view either
				self.assertIn("error", insurance_overview())
				continue
			self.assertTrue(insurance_overview()["ok"])
			self.assertEqual(animal_cover_form({"animal": self.a})["current"]["policy"], r["policy"])
			policy_document(doc_id)
			self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))
		self._as(["Livestock Vet"])  # a vet reads Animal, so reads cover
		self.assertTrue(insurance_overview()["ok"])
		self._as(["Employee"])
		self.assertIn("error", insurance_overview())

	def test_the_accountant_enters_cover_and_views_the_document(self):
		from upande_livestock.serverscripts.animals.policy_document import policy_document

		self._as(["Livestock Accountant"])
		r = save_animal_cover({"animals": [self.a], **self.details()})
		self.assertTrue(r.get("ok"), r)
		self.policies.append(r["policy"])
		self.assertTrue(r["document"]["url"].endswith("?file=" + r["document"]["id"]))
		policy_document(r["document"]["id"])
		self.assertEqual(frappe.local.response.display_content_as, "inline")
		self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))
		self.assertEqual(frappe.local.response.content_type, "application/pdf")
		self.assertTrue(insurance_overview()["ok"])

	def test_the_accountant_adds_an_animal_to_a_running_policy_without_accounts_manager(self):
		from upande_livestock.serverscripts.animals.insure_animal import insure_animal

		r = save_animal_cover({"animals": [self.b], **self.details()})
		self.policies.append(r["policy"])
		self._as(["Livestock Accountant"])
		self.assertNotIn("Accounts Manager", frappe.get_roles())
		out = insure_animal({"animal": self.a, "policy": r["policy"], "endorsement_no": "E-1"})
		if "Premium Item" in out.get("error", ""):
			# Past the role gate and into Upande Asset's premium rules; this site lacks the setting.
			return
		self.assertTrue(out.get("ok"), out)
		asset = frappe.db.get_value("Animal", self.a, "asset_link")
		self.assertTrue(frappe.db.exists("Insurance Policy Asset", {"parent": r["policy"], "asset": asset}))
