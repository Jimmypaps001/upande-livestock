# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The CEO's emails leave at once, reach the people holding the role, and never undo the step that sent them."""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from upande_livestock.serverscripts.common import notify_mail, signing
from upande_livestock.serverscripts.tests.test_insure_and_sale_alert import _user

CEO = "zz_mail_ceo@example.com"
OFF = "zz_mail_ceo_off@example.com"
ADMIN = "zz_mail_sysman@example.com"


class _Queue:
	name = "EQ-ZZ-1"


def _added_callbacks(before):
	"""The after-commit callbacks registered since `before` (run by hand: a test must not commit)."""
	queue = frappe.db.after_commit._functions
	fns = list(queue)[before:]
	# Frappe 15 has cut(); 16 keeps a deque and no cut. Drop what was added either way.
	while len(queue) > before:
		queue.pop()
	return fns


class TestWhoIsEmailed(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("ceo_mail")
		self.addCleanup(frappe.db.rollback, save_point="ceo_mail")
		_user(CEO, ["Livestock CEO"])
		_user(OFF, ["Livestock CEO"])
		frappe.db.set_value("User", OFF, "enabled", 0)
		_user(ADMIN, ["System Manager"])

	def test_enabled_ceos_only_and_not_a_system_manager_in_their_place(self):
		got = {p["user"]: p for p in notify_mail.holders("Livestock CEO")}
		self.assertIn(CEO, got)
		self.assertEqual(got[CEO]["email"], CEO)
		self.assertNotIn(OFF, got)
		self.assertNotIn(ADMIN, got)
		self.assertNotIn("Administrator", got)

	def test_a_request_rings_the_bell_and_emails_every_ceo(self):
		case = frappe._dict(doctype="Livestock Disposal", name="ZZ-CASE-MAIL")
		with mock.patch.object(notify_mail, "deliver", return_value={"to": [CEO], "sent": "now", "warning": None}) as d:
			got = signing.request_signature(case, "custom_ceo_signature", "Livestock CEO", "Subj", "<p>x</p>")
		self.assertIn(CEO, got["told"])
		self.assertIn(CEO, d.call_args.args[0])
		self.assertNotIn(ADMIN, d.call_args.args[0])
		self.assertIsNone(got["warning"])
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": CEO, "document_name": "ZZ-CASE-MAIL"}))

	def test_no_ceo_with_an_email_is_a_warning_not_a_failure(self):
		case = frappe._dict(doctype="Livestock Disposal", name="ZZ-CASE-MAIL")
		with mock.patch.object(notify_mail, "holders", return_value=[{"user": CEO, "email": None, "full_name": "C"}]), \
				mock.patch("frappe.sendmail") as mail:
			got = signing.request_signature(case, "custom_ceo_signature", "Livestock CEO", "Subj", "<p>x</p>")
		mail.assert_not_called()
		self.assertEqual(got["told"], [CEO])
		self.assertIn("email address", got["warning"])

	def test_nobody_holding_the_role_stops_the_request(self):
		case = frappe._dict(doctype="Livestock Disposal", name="ZZ-CASE-MAIL")
		with mock.patch.object(notify_mail, "holders", return_value=[]):
			self.assertRaises(frappe.ValidationError, signing.request_signature, case, "f", "Livestock CEO", "S", "M")


class TestSentAtOnce(IntegrationTestCase):
	def test_queued_in_the_transaction_and_sent_the_moment_it_commits(self):
		before = len(frappe.db.after_commit._functions)
		with mock.patch.object(notify_mail, "outgoing_ready", return_value=True), \
				mock.patch.object(notify_mail, "pick_sender", return_value="quiet@example.com"), \
				mock.patch("frappe.sendmail", return_value=_Queue()) as mail:
			got = notify_mail.deliver([CEO, CEO, None], "Subj", "<p>x</p>", "Livestock Disposal", "ZZ-1")
		self.assertEqual(got, {"to": [CEO], "sender": "quiet@example.com", "sent": "now", "warning": None})
		kw = mail.call_args.kwargs
		self.assertEqual(kw["recipients"], [CEO])
		self.assertEqual(kw["sender"], "quiet@example.com")
		self.assertNotIn("now", kw)  # queued here; sent after the commit, not inside it
		fns = _added_callbacks(before)
		self.assertEqual(len(fns), 1)
		with mock.patch.object(notify_mail, "_send_queued_now") as send:
			fns[0]()
		send.assert_called_once_with("EQ-ZZ-1")

	def test_an_smtp_failure_is_logged_and_left_for_the_queue(self):
		q = mock.Mock(status="Not Sent")
		q.send.side_effect = Exception("smtp down")
		with mock.patch("frappe.get_doc", return_value=q), mock.patch("frappe.log_error") as log, \
				mock.patch("frappe.db.commit") as commit:
			notify_mail._send_queued_now("EQ-ZZ-1")  # does not raise
		log.assert_called_once()
		commit.assert_called_once()

	def test_already_sent_is_not_sent_twice(self):
		q = mock.Mock(status="Sent")
		with mock.patch("frappe.get_doc", return_value=q):
			notify_mail._send_queued_now("EQ-ZZ-1")
		q.send.assert_not_called()

	def test_no_outgoing_account_sends_nothing_and_says_so(self):
		before = len(frappe.db.after_commit._functions)
		with mock.patch.object(notify_mail, "outgoing_ready", return_value=False), mock.patch("frappe.sendmail") as mail:
			got = notify_mail.deliver([CEO], "Subj", "<p>x</p>")
		mail.assert_not_called()
		self.assertEqual(got["to"], [])
		self.assertIn("No outgoing email account", got["warning"])
		self.assertEqual(_added_callbacks(before), [])

	def test_a_mail_that_cannot_be_built_never_raises(self):
		with mock.patch.object(notify_mail, "outgoing_ready", return_value=True), \
				mock.patch("frappe.sendmail", side_effect=Exception("bad")), mock.patch("frappe.log_error"):
			got = notify_mail.deliver([CEO], "Subj", "<p>x</p>")
		self.assertEqual(got["to"], [])
		self.assertTrue(got["warning"])


class _Scp:
	"""A stand-in for upande_scp's reports/report_sender (the real ranking is tested there)."""

	def __init__(self, accounts, company_sender="company@example.com", fail=False):
		self.accounts, self.company_sender, self.fail = accounts, company_sender, fail
		self.asked_company = "unset"

	def account_rates(self):
		if self.fail:
			raise Exception("no Email Queue")
		return {"accounts": self.accounts}

	@staticmethod
	def suggest(accounts):
		# the same order upande_scp uses: none failing, then the smallest backlog
		if not accounts:
			return None
		return min(accounts, key=lambda a: (a["failed"] > 0, a["failed"], a["queued"] + a["last_hour"]))["name"]

	def report_sender(self, company=None):
		self.asked_company = company
		return self.company_sender


def _acct(name, email, failed=0, queued=0, last_hour=0, default=0):
	return {"name": name, "email_id": email, "failed": failed, "queued": queued, "last_hour": last_hour,
	        "is_default": default}


class TestWhichAccountSends(IntegrationTestCase):
	def test_the_account_without_a_queue_or_failures_is_chosen(self):
		scp = _Scp([
			_acct("Karen Roses", "kr@example.com", queued=40, default=1),
			_acct("Karen Roses Notification", "krn@example.com", failed=3),
			_acct("Kaitet Limited Notifications", "kaitet@example.com", queued=0, last_hour=2),
		])
		with mock.patch.object(notify_mail, "_scp", return_value=scp):
			self.assertEqual(notify_mail.pick_sender("Kaitet Limited"), "kaitet@example.com")

	def test_no_ranking_falls_back_to_the_companys_report_sender(self):
		scp = _Scp([])
		with mock.patch.object(notify_mail, "_scp", return_value=scp):
			self.assertEqual(notify_mail.pick_sender("Kaitet Limited"), "company@example.com")
		self.assertEqual(scp.asked_company, "Kaitet Limited")

	def test_a_ranking_error_falls_back_and_never_raises(self):
		scp = _Scp([], fail=True)
		with mock.patch.object(notify_mail, "_scp", return_value=scp), mock.patch("frappe.log_error"):
			self.assertEqual(notify_mail.pick_sender(), "company@example.com")

	def test_without_upande_scp_frappe_picks_its_default(self):
		with mock.patch.object(notify_mail, "_scp", return_value=None):
			self.assertIsNone(notify_mail.pick_sender())

	def test_upande_scp_is_imported_when_installed(self):
		# kaitet.local has upande_scp; a site without it gets None from _scp (not an ImportError).
		mod = notify_mail._scp()
		if "upande_scp" in frappe.get_installed_apps():
			self.assertTrue(hasattr(mod, "suggest") and hasattr(mod, "account_rates"))
