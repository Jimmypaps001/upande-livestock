# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The sale route of culling, end to end: CEO -> vet -> buyer -> value -> paid -> delivery note -> CEO signs.

Each test names a guard or a transition. The paid-path tests submit a real
Sales Invoice and pay it with a Payment Entry (ERPNext's own route); a site that
cannot do that is skipped rather than failed.
"""

import base64
import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from upande_livestock.serverscripts.common import culling, disposal_form, signing
from upande_livestock.serverscripts.culling.approve_cull import approve_cull
from upande_livestock.serverscripts.culling.ceo_approve_cull import ceo_approve_cull
from upande_livestock.serverscripts.culling.ceo_approve_value import ceo_approve_value
from upande_livestock.serverscripts.culling.ceo_approvals import ceo_approvals
from upande_livestock.serverscripts.culling.cull_board import cull_board
from upande_livestock.serverscripts.culling.cull_trail import cull_trail
from upande_livestock.serverscripts.culling.generate_delivery_note import generate_delivery_note
from upande_livestock.serverscripts.culling.post_cull import post_cull
from upande_livestock.serverscripts.culling.raise_cull import raise_cull
from upande_livestock.serverscripts.culling.reject_cull import reject_cull
from upande_livestock.serverscripts.culling.send_for_ceo_approval import send_for_ceo_approval
from upande_livestock.serverscripts.culling.sign_disposal_form import sign_disposal_form
from upande_livestock.serverscripts.culling.vet_verdict import vet_verdict
from upande_livestock.serverscripts.tests.cull_flow_helpers import ensure_ceo
from upande_livestock.serverscripts.tests.test_culling import _employee
from upande_livestock.serverscripts.tests.test_sale_invoice_terms import _Base

SIGNATURE = "data:image/png;base64," + base64.b64encode(b"x" * 200).decode()


def submit_invoice(name):
	"""Submit as Accounts would. The company's default letter head may name one the site lacks."""
	si = frappe.get_doc("Sales Invoice", name)
	if si.letter_head and not frappe.db.exists("Letter Head", si.letter_head):
		si.letter_head = None
	si.flags.ignore_permissions = True
	si.submit()
	return si


def ok(got):
	assert got.get("ok"), got
	return got


class _SaleBase(_Base):
	tag = "ZZ SALE FLOW COW"

	def setUp(self):
		super().setUp()
		ensure_ceo()
		self.buyer_name = self.buyer()
		self.case = ok(raise_cull({"animal": self.tag, "flow": culling.SALE}))["name"]
		frappe.db.commit()
		self.addCleanup(self.undo_documents)

	def undo_documents(self):
		"""Cancel what a paid sale leaves in the books, so the disposal itself can be tidied.

		The disposal is unlinked from them first (a link would stop their cancel); an
		invoice and note that stay submitted would stop the buyer being removed.
		"""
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

	def status(self):
		return frappe.db.get_value("Livestock Disposal", self.case, "custom_review_status")

	def to_vet(self):
		ok(send_for_ceo_approval({"case": self.case}))
		ok(ceo_approve_cull({"case": self.case}))

	def to_buyer(self):
		self.to_vet()
		ok(vet_verdict({"case": self.case, "verdict": "Fit for sale"}))

	def to_value(self, price=80000):
		self.to_buyer()
		got = ok(approve_cull({"case": self.case, "sale_price": price, "customer": self.buyer_name}))
		self.invoice = got["sales_invoice"]
		frappe.db.commit()
		return got

	def to_payment(self):
		self.to_value()
		ok(ceo_approve_value({"case": self.case}))
		frappe.db.commit()

	def pay(self):
		"""Submit the invoice and pay it by Payment Entry, as Accounts would."""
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
		except Exception as e:  # a site whose books cannot take this invoice
			frappe.db.rollback()
			raise unittest.SkipTest(f"cannot submit and pay an invoice here: {str(e)[:120]}")
		frappe.db.commit()

	def drop_payment(self, name):
		doc = frappe.get_doc("Payment Entry", name)
		if doc.docstatus == 1:
			doc.cancel()
		frappe.db.commit()


class TestTheCeoComesFirst(_SaleBase):
	def test_a_sale_is_raised_as_a_draft_and_sent_to_the_ceo(self):
		self.assertEqual(self.status(), culling.DRAFT)
		got = ok(send_for_ceo_approval({"case": self.case}))
		self.assertEqual(self.status(), culling.AWAITING_CEO)
		self.assertIn(ensure_ceo(), got["told"])
		self.assertEqual(frappe.db.get_value("Livestock Disposal", self.case, "custom_sent_by"), frappe.session.user)

	def test_the_proposal_email_lists_the_cow_and_her_stats(self):
		from upande_livestock.serverscripts.common import cull_mail

		subject, body = cull_mail.proposal([frappe.get_doc("Livestock Disposal", self.case)])
		self.assertTrue(subject.startswith("Culling proposal: "), subject)
		self.assertIn(self.tag, subject)
		self.assertIn(self.tag, body)
		self.assertIn("/livestock_app#/approvals", body)
		self.assertIn(frappe.utils.get_fullname(frappe.session.user), body)  # who proposed her

	def test_the_proposal_email_goes_to_the_ceo_at_once(self):
		from unittest import mock

		from upande_livestock.serverscripts.common import notify_mail

		with mock.patch.object(notify_mail, "outgoing_ready", return_value=True), mock.patch("frappe.sendmail") as mail:
			got = ok(send_for_ceo_approval({"case": self.case}))
		self.assertEqual(self.status(), culling.AWAITING_CEO)
		self.assertIn(ensure_ceo(), mail.call_args.kwargs["recipients"])
		self.assertTrue(mail.call_args.kwargs["subject"].startswith("Culling proposal"))
		self.assertIn(ensure_ceo(), got["emailed"])

	def test_the_proposal_is_queued_with_the_case_or_says_why_not(self):
		"""The real queue: an Email Queue row for the case, addressed to the CEO; a site with
		no outgoing account sends the case on and says the email did not go."""
		from upande_livestock.serverscripts.common import notify_mail

		started = frappe.utils.now_datetime()
		got = ok(send_for_ceo_approval({"case": self.case}))
		self.assertEqual(self.status(), culling.AWAITING_CEO)
		if not notify_mail.outgoing_ready():
			self.assertIn("No outgoing email account", got["mail_warning"])
			return
		rows = frappe.get_all("Email Queue", filters={"reference_doctype": "Livestock Disposal",
		                                               "reference_name": self.case, "creation": [">=", started]},
		                      pluck="name")

		def drop():
			for r in rows:
				frappe.delete_doc("Email Queue", r, force=True, ignore_permissions=True)
			frappe.db.commit()

		self.addCleanup(drop)
		self.assertEqual(len(rows), 1)
		to = frappe.get_all("Email Queue Recipient", filters={"parent": rows[0]}, pluck="recipient")
		self.assertIn(ensure_ceo(), to)

	def test_the_vet_cannot_see_her_before_the_ceo_approves(self):
		ok(send_for_ceo_approval({"case": self.case}))
		got = vet_verdict({"case": self.case, "verdict": "Fit for sale"})
		self.assertIn("cannot be seen by a vet yet", got.get("error", ""))

	def test_the_manager_cannot_pick_a_buyer_before_the_vet(self):
		self.to_vet()
		got = approve_cull({"case": self.case, "sale_price": 1000, "customer": self.buyer_name})
		self.assertIn("cannot be approved yet", got.get("error", ""))

	def test_only_the_ceo_approves_for_culling(self):
		ok(send_for_ceo_approval({"case": self.case}))
		mgr = "zz.mgr.test@example.com"
		if not frappe.db.exists("User", mgr):
			frappe.get_doc({"doctype": "User", "email": mgr, "first_name": "ZZ Mgr", "send_welcome_email": 0,
			                "roles": [{"role": "Livestock Manager"}]}).insert(ignore_permissions=True)
			frappe.db.commit()
		frappe.set_user(mgr)
		try:
			got = ceo_approve_cull({"case": self.case})
		finally:
			frappe.set_user("Administrator")
		self.assertIn("Livestock CEO", got.get("error", ""))
		self.assertEqual(self.status(), culling.AWAITING_CEO)

	def test_approval_tags_the_animal_and_sends_her_to_the_vet(self):
		ok(send_for_ceo_approval({"case": self.case}))
		got = ok(ceo_approve_cull({"case": self.case}))
		self.assertEqual(got["status"], culling.AWAITING_VET)
		self.assertTrue(frappe.db.get_value("Animal", self.tag, "custom_approved_for_culling"))
		self.assertTrue(frappe.db.get_value("Livestock Disposal", self.case, "custom_ceo_approved_by"))

	def test_a_refusal_clears_the_tag(self):
		self.to_vet()
		ok(reject_cull({"case": self.case, "reason": "Keep her another season"}))
		self.assertEqual(self.status(), culling.REJECTED)
		self.assertFalse(frappe.db.get_value("Animal", self.tag, "custom_approved_for_culling"))

	def test_the_approvals_page_lists_her_with_stats_and_finance(self):
		ok(send_for_ceo_approval({"case": self.case}))
		items = ok(ceo_approvals({}))["items"]
		mine = [i for i in items if i["name"] == self.case]
		self.assertEqual(len(mine), 1)
		self.assertEqual(mine[0]["action"], "approve_cull")
		self.assertIn("finance", mine[0]["stats"])
		self.assertIn("breakdown", mine[0]["stats"]["finance"])
		self.assertTrue(mine[0]["proposed_by"])
		self.assertTrue(mine[0]["proposed_on"])
		urls = [x["url"] for x in mine[0]["links"]]
		self.assertIn(f"/app/livestock-disposal/{self.case}", [u.replace("%20", " ") for u in urls])
		self.assertTrue(all(u.startswith("/") for u in urls))  # relative: the host the CEO is on


class TestTheInvoiceWaitsForTheCeosValue(_SaleBase):
	def test_agreeing_the_buyer_drafts_the_invoice_and_asks_the_ceo_for_the_value(self):
		got = self.to_value()
		self.assertEqual(got["status"], culling.AWAITING_VALUE)
		si = frappe.get_doc("Sales Invoice", self.invoice)
		self.assertEqual(si.docstatus, 0)
		self.assertEqual(si.customer, self.buyer_name)
		self.assertIn(ensure_ceo(), got["told"])
		self.assertTrue(frappe.db.exists("Notification Log", {
			"for_user": ensure_ceo(), "document_name": self.case, "subject": ["like", "Sale value to approve%"]}))

	def test_accounts_cannot_submit_the_invoice_before_the_ceo_approves_the_value(self):
		self.to_value()
		with self.assertRaises(frappe.ValidationError) as ctx:
			submit_invoice(self.invoice)
		self.assertIn("not been approved", str(ctx.exception))

	def test_the_ceo_approves_the_value_the_invoice_shows(self):
		self.to_value(price=91000)
		got = ok(ceo_approve_value({"case": self.case}))
		self.assertEqual(got["status"], culling.AWAITING_PAYMENT)
		self.assertEqual(frappe.db.get_value("Livestock Disposal", self.case, "custom_approved_value"), 91000)

	def test_refusing_the_value_removes_the_draft_invoice(self):
		self.to_value()
		ok(reject_cull({"case": self.case, "reason": "Price too low"}))
		self.assertFalse(frappe.db.exists("Sales Invoice", self.invoice))
		self.assertFalse(frappe.db.get_value("Livestock Disposal", self.case, "sales_invoice"))


class TestNothingMovesBeforeItIsPaid(_SaleBase):
	def test_no_delivery_note_before_the_invoice_is_paid(self):
		self.to_payment()
		got = generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE})
		self.assertIn("not been submitted", got.get("error", ""))

	def test_no_delivery_note_while_the_invoice_is_submitted_but_unpaid(self):
		self.to_payment()
		try:
			submit_invoice(self.invoice)
		except Exception as e:
			frappe.db.rollback()
			raise unittest.SkipTest(f"cannot submit an invoice here: {str(e)[:100]}")
		frappe.db.commit()
		self.addCleanup(lambda: (frappe.get_doc("Sales Invoice", self.invoice).cancel(), frappe.db.commit()))
		got = generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE})
		self.assertIn("not paid", got.get("error", ""))

	def test_a_delivery_note_cannot_be_submitted_for_an_unpaid_sale(self):
		from upande_livestock.serverscripts.common import disposal_flow

		self.to_payment()
		stub = frappe._dict(custom_livestock_disposal=self.case)
		with self.assertRaises(frappe.ValidationError):
			disposal_flow.delivery_note_before_submit(stub)

	def test_the_ceo_cannot_sign_before_the_delivery_note(self):
		self.to_payment()
		got = sign_disposal_form({"case": self.case, "signature": SIGNATURE, "operator": _employee()})
		self.assertIn("cannot be signed yet", got.get("error", ""))

	def test_a_sale_cannot_be_posted_by_the_old_route(self):
		self.to_payment()
		got = post_cull({"case": self.case})
		self.assertIn("cannot be posted yet", got.get("error", ""))
		self.assertEqual(frappe.db.get_value("Animal", self.tag, "disabled"), 0)


class TestPaidDeliveryAndSigning(_SaleBase):
	def setUp(self):
		super().setUp()
		self.to_payment()
		self.pay()

	def test_the_delivery_note_needs_the_managers_signature(self):
		got = generate_delivery_note({"case": self.case})
		self.assertIn("Sign the disposal form", got.get("error", ""))

	def test_the_delivery_note_carries_the_form_and_waits_for_the_ceo(self):
		got = ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		self.assertEqual(got["status"], culling.AWAITING_SIGNATURE)
		dn = frappe.get_doc("Delivery Note", got["delivery_note"])
		self.assertEqual(dn.custom_livestock_disposal, self.case)
		self.assertEqual(dn.custom_ear_tag, self.tag)
		self.assertEqual(dn.custom_buyer_name, frappe.db.get_value("Customer", self.buyer_name, "customer_name"))
		self.assertEqual(dn.custom_approved_value, 80000)
		self.assertEqual(dn.custom_receipt_number, "MPESA-TEST")
		self.assertEqual(dn.custom_amount_paid, 80000)
		self.assertTrue(signing.verify(dn, "custom_manager_signature"))
		self.assertFalse(signing.verify(dn, "custom_ceo_signature"))

	def test_the_print_format_renders_the_form(self):
		got = ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		html = frappe.get_print("Delivery Note", got["delivery_note"], "Disposal Approval Form")
		# The header names the farm the sale is under (the first Herd asset's company on
		# this site, not always Westwood Dairies), from print branding.
		from upande_livestock.serverscripts.common.print_branding import get_print_branding

		farm = get_print_branding(frappe.db.get_value("Delivery Note", got["delivery_note"], "company")).name
		for text in ("DISPOSAL APPROVAL FORM", "Burn Number", "To be filled by Accountant",
		             "To be filled by Security", farm, self.tag, "MPESA-TEST", "data:image/png"):
			self.assertIn(text, html)

	def test_unsigned_boxes_print_blank_not_a_broken_image(self):
		got = ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		name = got["delivery_note"]
		html = frappe.get_print("Delivery Note", name, "Disposal Approval Form")
		self.assertEqual(html.count('class="sig"'), 1)  # only the manager has signed
		self.assertEqual(html.count('class="blanksig"'), 3)
		for field in ("custom_ceo_signature", "custom_accountant_signature", "custom_security_signature"):
			frappe.db.set_value("Delivery Note", name, field, SIGNATURE)
		frappe.db.set_value("Delivery Note", name, "custom_manager_signature", "")
		html = frappe.get_print("Delivery Note", name, "Disposal Approval Form")
		self.assertEqual(html.count('class="sig"'), 3)
		self.assertEqual(html.count('class="blanksig"'), 1)
		frappe.db.set_value("Delivery Note", name, "custom_ceo_signature", "not-an-image")
		html = frappe.get_print("Delivery Note", name, "Disposal Approval Form")
		self.assertNotIn('src="not-an-image"', html)

	def test_the_ceo_signs_and_the_animal_leaves_for_good(self):
		ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		got = ok(sign_disposal_form({"case": self.case, "signature": SIGNATURE, "operator": _employee()}))
		self.assertEqual(got["status"], culling.POSTED)
		self.assertEqual(got["herd_now"], culling.CULL_HERD)
		a = frappe.db.get_value("Animal", self.tag, ["status", "disabled", "current_herd"], as_dict=True)
		self.assertEqual((a.status, a.disabled, a.current_herd), ("Sold", 1, culling.CULL_HERD))
		self.assertEqual(frappe.db.get_value("Asset", self.asset, "status"), "Sold")
		dn = frappe.get_doc("Delivery Note", frappe.db.get_value("Livestock Disposal", self.case, "custom_delivery_note"))
		self.assertEqual(dn.docstatus, 1)
		self.assertTrue(signing.verify(dn, "custom_ceo_signature"))
		# The sale was not raised a second time at posting.
		self.assertEqual(frappe.db.count("Sales Invoice", {"customer": self.buyer_name}), 1)

	def test_the_ceo_signature_must_be_drawn(self):
		ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		frappe.db.commit()  # a refused signing rolls the request back; the note must outlive it
		got = sign_disposal_form({"case": self.case, "signature": ""})
		self.assertIn("Draw your signature", got.get("error", ""))
		self.assertEqual(self.status(), culling.AWAITING_SIGNATURE)
		self.assertEqual(frappe.db.get_value("Animal", self.tag, "disabled"), 0)

	def test_the_trail_names_who_and_when(self):
		ok(generate_delivery_note({"case": self.case, "manager_signature": SIGNATURE}))
		ok(sign_disposal_form({"case": self.case, "signature": SIGNATURE, "operator": _employee()}))
		got = ok(cull_trail({"animal": self.tag}))
		labels = [s["label"] for s in got["cases"][0]["trail"]]
		for label in ("Sent for approval", "Approved for culling by the CEO", "Sale value approved by the CEO",
		              "Disposal form signed by the CEO"):
			self.assertIn(label, labels)
		board = ok(cull_board({}))
		self.assertIn(self.case, [r["name"] for r in board["recent"]])


class TestTheSigningSeam(IntegrationTestCase):
	def test_a_signature_is_a_png_data_url(self):
		self.assertTrue(signing.is_signature(SIGNATURE))
		self.assertFalse(signing.is_signature("scribble"))
		self.assertFalse(signing.is_signature(None))

	def test_the_form_declares_all_four_signatures(self):
		names = {f["fieldname"] for f in disposal_form.delivery_note_fields() if f["fieldtype"] == "Signature"}
		self.assertEqual(names, set(disposal_form.SIGNATURES))
