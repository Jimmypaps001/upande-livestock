# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The insurance claim routes of culling: ONE flow for an insured animal being disposed of.

Route A: proposal -> CEO -> vet -> the Livestock Accountant claims the insurer (Total Loss, sum insured)
         -> insurer decides (her Asset is scrapped, claim approved) -> CEO signs the disposal record.
Route B: the insurer confirms she died -> Salvage (the sale steps) with an Impairment claim for the SUM
         INSURED MINUS THE SALVAGE SALE; or no salvage, which ends like A.

The claim is Upande Asset's own Insurance Claim; a site without it skips these. The shared Herd asset is
put under a throwaway policy and the company's claim accounts are filled for the test only, both put back.
"""

import contextlib
import unittest
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from upande_livestock.patches import migrate_losses_to_claims
from upande_livestock.serverscripts.animals.save_animal_cover import save_animal_cover
from upande_livestock.serverscripts.common import asset_cover, claims, culling, loss, signing
from upande_livestock.serverscripts.culling.approve_cull import approve_cull
from upande_livestock.serverscripts.culling.ceo_approvals import ceo_approvals
from upande_livestock.serverscripts.culling.ceo_approve_cull import ceo_approve_cull
from upande_livestock.serverscripts.culling.ceo_approve_value import ceo_approve_value
from upande_livestock.serverscripts.culling.confirm_insurer_death import confirm_insurer_death
from upande_livestock.serverscripts.culling.cull_board import cull_board
from upande_livestock.serverscripts.culling.cull_trail import cull_trail
from upande_livestock.serverscripts.culling.disposal_claims import disposal_claims
from upande_livestock.serverscripts.culling.generate_delivery_note import generate_delivery_note
from upande_livestock.serverscripts.culling.raise_cull import raise_cull
from upande_livestock.serverscripts.culling.raise_disposal_claim import raise_disposal_claim
from upande_livestock.serverscripts.culling.reject_cull import reject_cull
from upande_livestock.serverscripts.culling.send_for_ceo_approval import send_for_ceo_approval
from upande_livestock.serverscripts.culling.settle_disposal_claim import settle_disposal_claim
from upande_livestock.serverscripts.culling.sign_disposal_form import sign_disposal_form
from upande_livestock.serverscripts.culling.start_salvage import start_salvage
from upande_livestock.serverscripts.culling.vet_verdict import vet_verdict
from upande_livestock.serverscripts.tests.cull_flow_helpers import ensure_ceo
from upande_livestock.serverscripts.tests.test_culling import _employee
from upande_livestock.serverscripts.tests.test_culling_sale_flow import SIGNATURE, ok, submit_invoice
from upande_livestock.serverscripts.tests.test_insurance_cover import PDF
from upande_livestock.serverscripts.tests.test_sale_invoice_terms import _Base

SUM_INSURED = 100000


class _Both:
	"""`with self.scrap_stub() as scrap:` gives the scrap mock and unwinds both patches."""

	def __init__(self, stack, scrap):
		self.stack, self.scrap = stack, scrap

	def __enter__(self):
		return self.scrap

	def __exit__(self, *exc):
		return self.stack.__exit__(*exc)


def _user(email, role):
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "ZZ " + role, "send_welcome_email": 0,
		                "roles": [{"role": role}]}).insert(ignore_permissions=True)
	frappe.db.commit()
	return email


def _as(email):
	frappe.set_user(email)
	frappe.clear_cache(user=email)


class _ClaimBase(_Base):
	tag = "ZZ CLAIM ROUTE COW"

	def setUp(self):
		super().setUp()
		if not asset_cover.available():
			raise unittest.SkipTest("Upande Asset insurance is not installed")
		self.addCleanup(frappe.set_user, "Administrator")
		ensure_ceo()
		self.policies = []
		self.addCleanup(self.drop_policy_and_claims)
		self.fill_claim_accounts()
		was = frappe.db.get_value("Asset", self.asset, "insurance_required")
		self.addCleanup(lambda: (frappe.db.set_value("Asset", self.asset, "insurance_required", was),
		                         frappe.db.commit()))
		self.insure()
		self.case = ok(raise_cull({"animal": self.tag, "flow": culling.CLAIM}))["name"]
		frappe.db.commit()
		self.addCleanup(self.undo_sale_documents)

	# -- set-up and tidy ------------------------------------------------------

	def fill_claim_accounts(self):
		"""Asset Settings claim accounts are empty here; fill them for this test only."""
		settings = frappe.get_doc("Asset Settings")
		row = next((r for r in settings.company_defaults if r.company == self.company), None)
		if not row:
			raise unittest.SkipTest("Asset Settings has no row for the asset's company")
		old = {f: row.get(f) for f in ("claim_recoverable_account", "claim_recovery_income_account",
		                                "claim_shortfall_account")}

		def pick(**f):
			return frappe.db.get_value("Account", {"company": self.company, "is_group": 0, "disabled": 0, **f}, "name")

		new = {"claim_recoverable_account": pick(account_type="Payable"),
		       "claim_recovery_income_account": pick(root_type="Income"),
		       "claim_shortfall_account": pick(root_type="Expense")}
		if not all(new.values()):
			raise unittest.SkipTest("no accounts to claim into")
		row.update(new)
		settings.flags.ignore_permissions = True
		settings.save()
		frappe.db.commit()

		def put_back():
			s = frappe.get_doc("Asset Settings")
			r = next(x for x in s.company_defaults if x.company == self.company)
			r.update(old)
			s.flags.ignore_permissions = True
			s.save()
			frappe.db.commit()

		self.addCleanup(put_back)

	def insure(self, sum_insured=SUM_INSURED):
		got = save_animal_cover({"animals": [self.tag], "policy_number": "ZZ-CLM-" + frappe.generate_hash(length=6),
		                         "insurer": "ZZ Claim Insurer", "start": add_days(today(), -5),
		                         "end": add_days(today(), 300), "sum_insured": sum_insured, "premium": 1000,
		                         "file": {"name": "policy.pdf", "content": PDF}})
		if not got.get("ok"):
			raise unittest.SkipTest("cannot insure here: {0}".format(str(got.get("error"))[:120]))
		self.policies.append(got["policy"])
		frappe.db.commit()

	def drop_policy_and_claims(self):
		frappe.set_user("Administrator")
		from frappe.model.workflow import apply_workflow

		for c in frappe.get_all("Insurance Claim", filters={"asset": self.asset}, pluck="name"):
			# A posted case links the claim and would stop its cancel: unlink first.
			frappe.db.set_value("Livestock Disposal", {"custom_insurance_claim": c}, "custom_insurance_claim", None,
			                    update_modified=False)
			claim = frappe.get_doc("Insurance Claim", c)
			for je in frappe.get_all("Journal Entry", filters={"insurance_claim": c, "docstatus": 1}, pluck="name"):
				entry = frappe.get_doc("Journal Entry", je)
				entry.flags.ignore_links = True
				entry.cancel()
			if claim.docstatus == 1:
				apply_workflow(frappe.get_doc("Insurance Claim", c), "Cancel")
			frappe.delete_doc("Insurance Claim", c, force=True, ignore_permissions=True)
		# A Total Loss scrapped her asset; put it back for the next test.
		if frappe.db.get_value("Asset", self.asset, "status") == "Scrapped":
			if frappe.db.get_value("Asset", self.asset, "journal_entry_for_scrap"):
				from upande_livestock.serverscripts.disposal.scrap_livestock_asset import restore_scrapped_asset

				restore_scrapped_asset(self.asset)
			else:
				frappe.db.set_value("Asset", self.asset, "status", "Submitted")
		for p in self.policies:
			if not frappe.db.exists("Insurance Policy", p):
				continue
			for je in frappe.get_all("Journal Entry", filters={"insurance_policy": p, "docstatus": 1}, pluck="name"):
				entry = frappe.get_doc("Journal Entry", je)
				entry.flags.ignore_links = True
				entry.cancel()
			for f in frappe.get_all("File", filters={"attached_to_name": p}, pluck="name"):
				frappe.delete_doc("File", f, force=True, ignore_permissions=True)
			doc = frappe.get_doc("Insurance Policy", p)
			if doc.docstatus == 1:
				doc.cancel()
			frappe.delete_doc("Insurance Policy", p, force=True, ignore_permissions=True)
		if frappe.db.exists("Supplier", "ZZ Claim Insurer"):
			frappe.delete_doc("Supplier", "ZZ Claim Insurer", force=True, ignore_permissions=True)
		frappe.db.commit()

	def undo_sale_documents(self):
		row = frappe.db.get_value("Livestock Disposal", self.case, ["sales_invoice", "custom_delivery_note"], as_dict=True)
		if not row:
			return
		frappe.db.set_value("Livestock Disposal", self.case, {"sales_invoice": None, "custom_delivery_note": None},
		                    update_modified=False)
		if row.custom_delivery_note and frappe.db.exists("Delivery Note", row.custom_delivery_note):
			dn = frappe.get_doc("Delivery Note", row.custom_delivery_note)
			if dn.docstatus == 1:
				dn.cancel()
			frappe.delete_doc("Delivery Note", dn.name, force=True, ignore_permissions=True)
		invoice = row.sales_invoice
		if invoice and frappe.db.exists("Sales Invoice", invoice):
			for pe in frappe.get_all("Payment Entry Reference", filters={"reference_name": invoice}, pluck="parent"):
				doc = frappe.get_doc("Payment Entry", pe)
				if doc.docstatus == 1:
					doc.cancel()
				frappe.delete_doc("Payment Entry", pe, force=True, ignore_permissions=True)
			si = frappe.get_doc("Sales Invoice", invoice)
			if si.docstatus == 1:
				si.cancel()
		frappe.db.commit()

	# -- steps ------------------------------------------------------------------

	def status(self):
		return frappe.db.get_value("Livestock Disposal", self.case, "custom_review_status")

	def to_vet(self):
		ok(send_for_ceo_approval({"case": self.case}))
		ok(ceo_approve_cull({"case": self.case}))

	def to_claim(self):
		self.to_vet()
		got = ok(vet_verdict({"case": self.case, "verdict": "Recommends disposal"}))
		self.assertEqual(got["status"], culling.AWAITING_CLAIM)
		frappe.db.commit()

	def to_death(self):
		self.to_claim()
		ok(confirm_insurer_death({"case": self.case, "death_cause": "Disease — other"}))
		frappe.db.commit()

	def attach_papers(self, claim):
		"""The claim's mandatory papers (Asset Settings lists them), attached as a private file would be."""
		for row in frappe.get_all("Insurance Claim Document", filters={"parent": claim}, pluck="name"):
			frappe.db.set_value("Insurance Claim Document", row, "attachment", "/files/test-claim-doc.pdf")
		frappe.db.commit()

	def claimed(self):
		self.to_claim()
		got = ok(raise_disposal_claim({"case": self.case}))
		self.attach_papers(got["claim"])
		return got

	def to_salvage_value(self, price=30000):
		self.to_death()
		ok(start_salvage({"case": self.case}))
		frappe.db.commit()
		got = ok(approve_cull({"case": self.case, "sale_price": price, "customer": self.buyer()}))
		self.invoice = got["sales_invoice"]
		ok(ceo_approve_value({"case": self.case}))
		frappe.db.commit()

	def pay(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		try:
			si = submit_invoice(self.invoice)
			pe = get_payment_entry("Sales Invoice", si.name)
			if pe.get("letter_head") and not frappe.db.exists("Letter Head", pe.letter_head):
				pe.letter_head = None
			if not pe.paid_to:
				acct = frappe.db.get_value("Account", {"company": si.company, "account_type": ["in", ["Cash", "Bank"]],
				                                       "is_group": 0, "disabled": 0,
				                                       "account_currency": frappe.get_cached_value("Company", si.company, "default_currency")}, "name")
				if not acct:
					raise unittest.SkipTest("no cash or bank account to receive the payment")
				pe.paid_to = acct
				pe.paid_to_account_currency = frappe.get_cached_value("Company", si.company, "default_currency")
				pe.target_exchange_rate = 1
			pe.reference_no = "MPESA-TEST"
			pe.reference_date = today()
			pe.insert(ignore_permissions=True)
			pe.submit()
		except unittest.SkipTest:
			raise
		except Exception as e:
			frappe.db.rollback()
			raise unittest.SkipTest("cannot submit and pay an invoice here: {0}".format(str(e)[:120]))
		frappe.db.commit()

	def scrap_stub(self):
		"""Stand in for ERPNext's scrap on the shared asset (marks it Scrapped; the tidy-up resets it)."""
		def scrap(case):
			frappe.db.set_value("Asset", self.asset, "status", "Scrapped")
			return self.asset

		# Upande Asset takes her off the policy when a Total Loss is approved, and cannot cancel that claim
		# afterwards (it re-validates a link to the claim it is cancelling), so the test leaves the policy alone.
		stack = contextlib.ExitStack()
		stack.enter_context(mock.patch("upande_asset.upande_asset.insurance.endorsement.remove_for_claim"))
		scrap_mock = stack.enter_context(mock.patch.object(claims, "scrap_for_claim", side_effect=scrap))
		return _Both(stack, scrap_mock)

	def reset_asset(self):
		frappe.db.set_value("Asset", self.asset, "status", "Submitted")


class TestTheCaseStartsLikeASale(_ClaimBase):
	def test_a_claim_case_is_a_draft_proposal_with_the_sum_insured_frozen(self):
		doc = frappe.get_doc("Livestock Disposal", self.case)
		self.assertEqual((doc.custom_cull_flow, doc.custom_review_status), (culling.CLAIM, culling.DRAFT))
		self.assertEqual(doc.custom_sum_insured, SUM_INSURED)
		self.assertEqual(doc.disposal_type, "Condemned")

	def test_it_walks_the_ceo_then_the_vet_then_waits_for_the_claim(self):
		got = ok(send_for_ceo_approval({"case": self.case}))
		self.assertEqual(got["status"], culling.AWAITING_CEO)
		ok(ceo_approve_cull({"case": self.case}))
		self.assertEqual(self.status(), culling.AWAITING_VET)
		got = ok(vet_verdict({"case": self.case, "verdict": "Recommends disposal"}))
		self.assertEqual(got["status"], culling.AWAITING_CLAIM)

	def test_the_vet_cannot_call_her_fit_for_a_sale_nobody_is_making(self):
		self.to_vet()
		got = vet_verdict({"case": self.case, "verdict": "Fit for sale"})
		self.assertIn("recommends disposal", got.get("error", "").lower())

	def test_the_vet_waits_for_the_ceo(self):
		ok(send_for_ceo_approval({"case": self.case}))
		got = vet_verdict({"case": self.case, "verdict": "Recommends disposal"})
		self.assertIn("cannot be seen by a vet yet", got.get("error", ""))

	def test_only_an_insured_animal_may_take_the_claim_route(self):
		bare = "ZZ UNINSURED COW"
		from upande_livestock.serverscripts.tests.test_operations import _make_cow, _purge, _purge_events_for

		_make_cow(bare)
		self.addCleanup(lambda: (_purge_events_for(bare), _purge("Animal", bare)))
		got = raise_cull({"animal": bare, "flow": culling.CLAIM})
		self.assertIn("error", got)
		self.assertTrue("insurance" in got["error"].lower() or "register" in got["error"].lower(), got)

	def test_the_claim_cannot_be_raised_before_the_vet(self):
		self.to_vet()
		got = raise_disposal_claim({"case": self.case})
		self.assertIn("cannot be claimed yet", got.get("error", ""))

	def test_a_claim_case_cannot_be_posted_by_the_old_route(self):
		from upande_livestock.serverscripts.culling.post_cull import post_cull

		self.to_claim()
		got = post_cull({"case": self.case})
		self.assertIn("cannot be posted yet", got.get("error", ""))


class TestRouteAClaimThenDispose(_ClaimBase):
	def test_the_claim_is_a_total_loss_for_the_sum_insured_and_the_case_is_insurance_claimed(self):
		got = self.claimed()
		self.assertEqual(got["status"], culling.CLAIMED)
		self.assertEqual(got["treatment"], "Total Loss")
		self.assertEqual(got["amount_claimed"], SUM_INSURED)
		claim = frappe.get_doc("Insurance Claim", got["claim"])
		self.assertEqual((claim.asset, claim.loss_treatment, claim.amount_claimed), (self.asset, "Total Loss", SUM_INSURED))
		self.assertEqual(frappe.db.get_value("Livestock Disposal", self.case, "custom_insurance_claim"), claim.name)

	def test_only_the_accountant_raises_a_claim(self):
		self.to_claim()
		for role in ("Livestock Manager", "Livestock CEO", "Livestock Vet"):
			_as(_user("zz.claim.{0}@example.com".format(role.split()[-1].lower()), role))
			got = raise_disposal_claim({"case": self.case})
			frappe.set_user("Administrator")
			self.assertIn("Livestock Accountant", got.get("error", ""), role)
		self.assertFalse(frappe.db.get_value("Livestock Disposal", self.case, "custom_insurance_claim"))

	def test_the_accountant_raises_it_without_any_accounts_role(self):
		self.to_claim()
		_as(_user("zz.claim.accountant@example.com", "Livestock Accountant"))
		self.assertNotIn("Accounts Manager", frappe.get_roles())
		got = raise_disposal_claim({"case": self.case})
		frappe.set_user("Administrator")
		self.assertTrue(got.get("ok"), got)
		self.assertEqual(self.status(), culling.CLAIMED)
		self.assertEqual(frappe.db.get_value("Livestock Disposal", self.case, "custom_claim_by"),
		                 "zz.claim.accountant@example.com")

	def test_a_second_claim_is_refused(self):
		self.claimed()
		got = raise_disposal_claim({"case": self.case})
		self.assertIn("already", got.get("error", ""))

	def test_the_ceo_cannot_sign_before_the_insurer_decides(self):
		self.claimed()
		got = sign_disposal_form({"case": self.case, "signature": SIGNATURE})
		self.assertIn("cannot be signed yet", got.get("error", ""))

	def test_the_insurer_approves_her_asset_is_scrapped_and_the_ceo_is_asked_to_sign(self):
		self.claimed()
		frappe.db.commit()
		with self.scrap_stub() as scrap:
			got = ok(settle_disposal_claim({"case": self.case, "decision": "Approved", "amount_approved": 90000}))
		scrap.assert_called_once()
		self.assertEqual(got["status"], culling.AWAITING_SIGNATURE)
		self.assertEqual(frappe.db.get_value("Livestock Disposal", self.case, "custom_review_status"),
		                 culling.AWAITING_SIGNATURE)
		claim = frappe.get_doc("Insurance Claim", got["claim"])
		self.assertEqual((claim.docstatus, claim.status, claim.amount_approved), (1, "Approved", 90000))
		items = ok(ceo_approvals({}))["items"]
		mine = [i for i in items if i["name"] == self.case]
		self.assertEqual(mine[0]["action"], "sign_form")
		self.assertFalse(mine[0]["has_delivery_note"])

	def test_a_total_loss_is_not_approved_while_her_asset_stands(self):
		self.claimed()
		frappe.db.commit()
		with mock.patch.object(claims, "scrap_for_claim", return_value=self.asset):
			got = settle_disposal_claim({"case": self.case, "decision": "Approved", "amount_approved": 90000})
		self.assertIn("Scrap Asset First", got.get("error", "") + str(frappe.local.message_log))
		self.assertEqual(self.status(), culling.CLAIMED)

	def test_the_ceo_signs_the_record_and_she_leaves_as_culled_with_no_delivery_note(self):
		self.claimed()
		frappe.db.commit()
		with self.scrap_stub():
			ok(settle_disposal_claim({"case": self.case, "decision": "Approved", "amount_approved": 90000}))
		frappe.db.commit()
		got = ok(sign_disposal_form({"case": self.case, "signature": SIGNATURE, "operator": _employee()}))
		self.assertEqual(got["status"], culling.POSTED)
		self.assertIsNone(got["delivery_note"])
		a = frappe.db.get_value("Animal", self.tag, ["status", "disabled", "current_herd"], as_dict=True)
		self.assertEqual((a.status, a.disabled, a.current_herd), ("Culled", 1, culling.CULL_HERD))
		doc = frappe.get_doc("Livestock Disposal", self.case)
		self.assertTrue(signing.verify(doc, "custom_ceo_signature"))
		self.assertEqual(doc.docstatus, 1)
		self.assertFalse(doc.sales_invoice)
		trail = ok(cull_trail({"animal": self.tag}))["cases"][0]
		labels = [s["label"] for s in trail["trail"]]
		for label in ("Insurance claimed", "Insurer decided the claim", "Disposal form signed by the CEO"):
			self.assertIn(label, labels)
		self.assertEqual(trail["outcome"], "Culled – disposed")
		self.assertNotIn("salvaged", labels[-1])
		self.reset_asset()

	def test_the_ceo_signature_must_be_drawn(self):
		self.claimed()
		with self.scrap_stub():
			ok(settle_disposal_claim({"case": self.case, "decision": "Approved", "amount_approved": 90000}))
		frappe.db.commit()
		got = sign_disposal_form({"case": self.case, "signature": ""})
		self.assertIn("Draw your signature", got.get("error", ""))
		self.assertEqual(frappe.db.get_value("Animal", self.tag, "disabled"), 0)
		self.reset_asset()

	def test_only_the_ceo_signs(self):
		self.claimed()
		with self.scrap_stub():
			ok(settle_disposal_claim({"case": self.case, "decision": "Approved", "amount_approved": 90000}))
		frappe.db.commit()
		_as(_user("zz.claim.mgr@example.com", "Livestock Manager"))
		got = sign_disposal_form({"case": self.case, "signature": SIGNATURE})
		frappe.set_user("Administrator")
		self.assertIn("Livestock CEO", got.get("error", ""))
		self.reset_asset()

	def test_a_rejected_claim_closes_the_case_and_clears_the_tag(self):
		self.claimed()
		frappe.db.commit()
		got = settle_disposal_claim({"case": self.case, "decision": "Rejected"})
		self.assertIn("Say why", got.get("error", ""))
		got = ok(settle_disposal_claim({"case": self.case, "decision": "Rejected", "reason": "Policy lapsed"}))
		self.assertEqual(got["status"], culling.REJECTED)
		self.assertFalse(frappe.db.get_value("Animal", self.tag, "custom_approved_for_culling"))
		self.assertIn("Policy lapsed", frappe.db.get_value("Livestock Disposal", self.case, "custom_rejected_reason"))

	def test_the_claim_moving_on_in_upande_asset_moves_the_case_too(self):
		"""Approving the claim in Upande Asset (not here) does the same as settling it here."""
		from frappe.model.workflow import apply_workflow

		got = self.claimed()
		claim = frappe.get_doc("Insurance Claim", got["claim"])
		with self.scrap_stub():
			claims.scrap_for_claim(frappe.get_doc("Livestock Disposal", self.case))
		claim = apply_workflow(frappe.get_doc("Insurance Claim", claim.name), "Record")
		claim = apply_workflow(frappe.get_doc("Insurance Claim", claim.name), "Start Assessment")
		claim = frappe.get_doc("Insurance Claim", claim.name)
		claim.amount_approved = 80000
		claim.save()
		with self.scrap_stub():
			apply_workflow(frappe.get_doc("Insurance Claim", claim.name), "Approve")
		self.assertEqual(self.status(), culling.AWAITING_SIGNATURE)
		self.reset_asset()


class TestRouteBDeathThenSalvage(_ClaimBase):
	def test_the_insurer_confirms_the_death_with_a_cause_from_the_list(self):
		self.to_claim()
		got = confirm_insurer_death({"case": self.case, "death_cause": "made up"})
		self.assertIn("Choose a cause", got.get("error", ""))
		got = ok(confirm_insurer_death({"case": self.case, "death_cause": "Disease — East Coast Fever",
		                                "remarks": "vet report seen"}))
		self.assertEqual(got["status"], culling.DEATH_CONFIRMED)
		doc = frappe.get_doc("Livestock Disposal", self.case)
		self.assertEqual(doc.custom_death_cause, "Disease — East Coast Fever")
		self.assertTrue(doc.custom_death_confirmed_by)
		self.assertIn("vet report seen", doc.reason_details)

	def test_death_cannot_be_confirmed_after_the_claim_is_raised(self):
		self.claimed()
		got = confirm_insurer_death({"case": self.case, "death_cause": "Unknown"})
		self.assertIn("cannot be marked as dead", got.get("error", ""))

	def test_salvage_waits_for_the_death(self):
		self.to_claim()
		got = start_salvage({"case": self.case})
		self.assertIn("cannot be salvaged", got.get("error", ""))

	def test_only_a_manager_starts_salvage(self):
		self.to_death()
		_as(_user("zz.claim.acc2@example.com", "Livestock Accountant"))
		got = start_salvage({"case": self.case})
		frappe.set_user("Administrator")
		self.assertIn("error", got)
		self.assertEqual(self.status(), culling.DEATH_CONFIRMED)

	def test_without_salvage_it_ends_like_route_a(self):
		self.to_death()
		got = ok(raise_disposal_claim({"case": self.case}))
		self.assertEqual(got["status"], culling.CLAIMED)
		self.assertEqual((got["treatment"], got["amount_claimed"]), ("Total Loss", SUM_INSURED))
		self.assertFalse(frappe.db.get_value("Livestock Disposal", self.case, "custom_salvage"))

	def test_salvage_runs_the_sale_steps_and_the_buyer_is_a_customer(self):
		self.to_death()
		got = ok(start_salvage({"case": self.case}))
		frappe.db.commit()
		self.assertEqual(got["status"], culling.AWAITING_APPROVAL)
		self.assertTrue(frappe.db.get_value("Livestock Disposal", self.case, "custom_salvage"))
		bad = approve_cull({"case": self.case, "sale_price": 1000})
		self.assertIn("buyer", bad.get("error", "").lower())
		got = ok(approve_cull({"case": self.case, "sale_price": 30000, "customer": self.buyer()}))
		self.assertEqual(got["status"], culling.AWAITING_VALUE)
		si = frappe.get_doc("Sales Invoice", got["sales_invoice"])
		self.assertEqual(si.docstatus, 0)

	def test_accounts_cannot_submit_the_salvage_invoice_before_the_ceo_approves_the_value(self):
		self.to_death()
		ok(start_salvage({"case": self.case}))
		frappe.db.commit()
		got = ok(approve_cull({"case": self.case, "sale_price": 30000, "customer": self.buyer()}))
		with self.assertRaises(frappe.ValidationError) as ctx:
			submit_invoice(got["sales_invoice"])
		self.assertIn("not been approved", str(ctx.exception))

	def test_the_claim_waits_for_the_ceo_to_approve_the_salvage_value(self):
		self.to_death()
		ok(start_salvage({"case": self.case}))
		frappe.db.commit()
		ok(approve_cull({"case": self.case, "sale_price": 30000, "customer": self.buyer()}))
		got = raise_disposal_claim({"case": self.case})
		self.assertIn("salvage value", got.get("error", ""))

	def test_the_claim_amount_is_the_sum_insured_minus_the_salvage_sale_as_an_impairment(self):
		self.to_salvage_value(price=30000)
		got = ok(raise_disposal_claim({"case": self.case}))
		self.assertEqual(got["treatment"], "Impairment")
		self.assertEqual(got["amount_claimed"], SUM_INSURED - 30000)
		claim = frappe.get_doc("Insurance Claim", got["claim"])
		self.assertEqual((claim.loss_treatment, claim.amount_claimed), ("Impairment", 70000))
		# A salvage case keeps its place on the sale chain: the claim does not move it.
		self.assertEqual(got["status"], culling.AWAITING_PAYMENT)
		amount, insured = claims.claim_amount(frappe.get_doc("Livestock Disposal", self.case))
		self.assertEqual((amount, insured), (70000, SUM_INSURED))

	def test_a_salvage_that_covers_the_sum_insured_leaves_nothing_to_claim(self):
		self.to_salvage_value(price=SUM_INSURED + 5000)
		got = raise_disposal_claim({"case": self.case})
		self.assertIn("nothing left to claim", got.get("error", ""))

	def test_the_ceo_cannot_sign_a_salvage_before_the_claim_is_raised(self):
		self.to_salvage_value()
		self.pay()
		ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		got = sign_disposal_form({"case": self.case, "signature": SIGNATURE, "operator": _employee()})
		self.assertIn("has not raised the insurance claim", got.get("error", ""))

	def test_the_whole_salvage_route_history_reads_culled_disposed_salvaged(self):
		self.to_salvage_value(price=30000)
		ok(raise_disposal_claim({"case": self.case}))
		self.pay()
		dn = ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))["delivery_note"]
		got = ok(sign_disposal_form({"case": self.case, "signature": SIGNATURE, "operator": _employee()}))
		self.assertEqual(got["status"], culling.POSTED)
		self.assertEqual(got["delivery_note"], dn)
		a = frappe.db.get_value("Animal", self.tag, ["status", "disabled", "current_herd"], as_dict=True)
		self.assertEqual((a.status, a.disabled, a.current_herd), ("Culled", 1, culling.CULL_HERD))
		self.assertEqual(frappe.db.get_value("Asset", self.asset, "status"), "Sold")
		trail = ok(cull_trail({"animal": self.tag}))["cases"][0]
		self.assertEqual(trail["outcome"], "Culled – disposed – salvaged")
		labels = [s["label"] for s in trail["trail"]]
		for label in ("Insurer confirmed the death", "Salvage sale started", "Insurance claimed",
		              "Sale value approved by the CEO"):
			self.assertIn(label, labels)
		self.assertEqual(labels[-1], "Culled – disposed – salvaged")
		board = ok(cull_board({}))
		self.assertIn(self.case, [r["name"] for r in board["recent"]])
		# The salvage was posted once: her asset was sold by the invoice, not scrapped again.
		self.assertFalse(frappe.db.get_value("Livestock Disposal", self.case, "writeoff_journal_entry"))


class TestTheClaimsListIsOnePlace(_ClaimBase):
	def test_a_raised_claim_is_listed_with_its_figures_for_everyone_who_reads(self):
		got = self.claimed()
		out = ok(disposal_claims({}))
		row = next(r for r in out["claims"] if r["case"] == self.case)
		self.assertEqual((row["claim"], row["loss_treatment"], row["amount_claimed"], row["sum_insured"]),
		                 (got["claim"], "Total Loss", SUM_INSURED, SUM_INSURED))
		self.assertIn("Death / Mortality", out["incident_types"])
		_as(_user("zz.claim.vet2@example.com", "Livestock Vet"))
		self.assertTrue(disposal_claims({}).get("ok"))
		frappe.set_user("Administrator")

	def test_a_user_without_any_livestock_role_sees_no_claims(self):
		_as(_user("zz.claim.nobody@example.com", "Employee"))
		out = disposal_claims({})
		frappe.set_user("Administrator")
		self.assertIn("error", out)

	def test_the_board_carries_the_claim_amount_while_it_waits(self):
		self.to_death()
		case = next(c for c in ok(cull_board({}))["cases"] if c["name"] == self.case)
		self.assertEqual(case["status"], culling.DEATH_CONFIRMED)
		self.assertEqual(case["claim_amount"], SUM_INSURED)


class TestTheSaleGateOnAPlainSale(_ClaimBase):
	"""Last week's gate, now fed by the Claim case instead of a Livestock Loss."""

	def test_an_open_claim_case_holds_a_direct_sale_until_the_claim_is_recorded(self):
		got = self.claimed()
		frappe.db.set_single_value("Livestock Settings", "sale_waits_for", "Insurer approved")
		self.addCleanup(frappe.db.set_single_value, "Livestock Settings", "sale_waits_for", loss.DEFAULT_GATE)
		message = loss.sale_gate_message(self.tag)
		self.assertIn(got["claim"], message)
		self.assertIsNone(loss.sale_gate_message(self.tag, exclude_case=self.case))
		frappe.db.set_single_value("Livestock Settings", "sale_waits_for", "Nothing")
		self.assertIsNone(loss.sale_gate_message(self.tag))

	def test_no_claim_means_no_gate(self):
		self.assertIsNone(loss.sale_gate_message(self.tag))

	def test_the_claim_requirement_levels(self):
		self.assertTrue(loss.claim_meets("Recorded", "Claim recorded"))
		self.assertFalse(loss.claim_meets("Draft", "Claim recorded"))
		self.assertFalse(loss.claim_meets("Recorded", "Insurer approved"))
		self.assertTrue(loss.claim_meets("Approved", "Insurer approved"))
		self.assertTrue(loss.claim_meets("Rejected", "Insurer approved"))


class TestLastWeeksLossesAreMigrated(_ClaimBase):
	def _loss(self, **kw):
		doc = frappe.get_doc({"doctype": "Livestock Loss", "animal": self.tag, "incident_date": today(),
		                      "status": "Awaiting claim", **kw})
		doc.flags.ignore_links = True
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "Livestock Loss", doc.name, force=True, ignore_permissions=True)
		return doc

	def _clear_case(self):
		frappe.db.delete("Livestock Disposal", {"animal": self.tag})
		frappe.db.commit()

	def test_an_open_loss_with_a_claim_becomes_a_claim_case_at_the_claims_step(self):
		self._clear_case()
		claim = self._draft_claim()
		loss_doc = self._loss(claim=claim.name, claim_status="Draft", notes="injured")
		migrate_losses_to_claims.execute()
		case = frappe.db.get_value("Livestock Disposal", {"animal": self.tag, "docstatus": 0},
		                           ["name", "custom_cull_flow", "custom_review_status", "custom_insurance_claim"],
		                           as_dict=True)
		self.assertEqual((case.custom_cull_flow, case.custom_review_status, case.custom_insurance_claim),
		                 (culling.CLAIM, culling.CLAIMED, claim.name))
		self.assertEqual(frappe.db.get_value("Livestock Loss", loss_doc.name, "status"), "Closed")
		self.addCleanup(frappe.db.delete, "Livestock Disposal", {"name": case.name})

	def test_it_is_idempotent(self):
		self._clear_case()
		claim = self._draft_claim()
		self._loss(claim=claim.name)
		migrate_losses_to_claims.execute()
		migrate_losses_to_claims.execute()
		self.assertEqual(frappe.db.count("Livestock Disposal", {"animal": self.tag}), 1)

	def test_a_waiting_sale_draft_becomes_a_claim_disposal(self):
		self._clear_case()
		claim = self._draft_claim()
		d = frappe.get_doc({"doctype": "Livestock Disposal", "animal": self.tag, "disposal_type": "Sold",
		                    "disposal_date": today(), "sale_price": 5000, "buyer_name": "Butcher"}).insert(ignore_permissions=True)
		self._loss(claim=claim.name, disposal=d.name)
		migrate_losses_to_claims.execute()
		d.reload()
		self.assertEqual((d.custom_cull_flow, d.disposal_type, d.custom_insurance_claim),
		                 (culling.CLAIM, "Condemned", claim.name))
		self.assertIn("Butcher", d.reason_details)

	def test_a_loss_without_a_claim_or_disposal_has_nothing_to_carry(self):
		self._clear_case()
		loss_doc = self._loss(status="Recorded")
		migrate_losses_to_claims.execute()
		self.assertEqual(frappe.db.count("Livestock Disposal", {"animal": self.tag}), 0)
		self.assertEqual(frappe.db.get_value("Livestock Loss", loss_doc.name, "status"), "Recorded")

	def _draft_claim(self):
		claim, _missing = claims.raise_claim(frappe._dict(
			animal=self.tag, disposal_date=today(), custom_sum_insured=SUM_INSURED, custom_salvage=0,
			get=lambda k, d=None: None, reason_details="migrated"), None, None, None)
		return claim
