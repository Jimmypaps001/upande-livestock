# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Livestock emails that leave at once, not when the email queue next runs.

A culling proposal or a form to sign waits on one person (the Livestock CEO), so
the email must reach her while the manager is still at the desk -- not up to
several minutes later when the scheduler flushes the queue, or never on a site
whose scheduler is off.

How `deliver` sends, and why in this order:

1. The email is QUEUED inside the request's transaction (an Email Queue row).
   It is part of the approval: if the approval fails and rolls back, no email
   about it exists.
2. Once the transaction COMMITS (the approval stands), that one queue row is
   sent straight away over SMTP (`frappe.db.after_commit`). Sending after the
   commit is what keeps a mail failure from ever undoing the approval, and keeps
   the SMTP send from committing a half-finished transaction (Frappe's
   immediate send commits as it records the status).
3. If the immediate send fails (SMTP down, wrong password), the row stays in the
   queue as Not Sent and the scheduler retries it: the queue is the fallback.
   The failure goes to the Error Log.

WHICH ACCOUNT. The email goes out from the outgoing Email Account that will
send it soonest: none failing in the last day, then the smallest backlog
(waiting + sent in the last hour). That ranking is upande_scp's, the one the
SCP report emails already use (`reports/report_sender.account_rates` +
`suggest`), reused rather than copied; when it has no answer, the account
upande_scp sets for the company (`report_sender(company)`), and when upande_scp
is not installed, Frappe's own default outgoing account. upande_scp is an
optional import here, never a required app.

With no outgoing Email Account on the site, Frappe cannot even queue an
email, so nothing is attempted. The caller gets back who was emailed and, when
the email cannot reach anybody, a `warning` sentence the desk shows (no CEO
with an email address, no outgoing email account). The bell entry and the
Approvals page carry the request either way.
"""

import frappe
from frappe import _

SKIP_USERS = ("Administrator", "Guest")


def holders(role: str) -> list[dict]:
	"""Enabled desk users holding `role`, with their email (None when it is not a valid address).

	Only the role itself: a System Manager is NOT emailed in the CEO's place. He may act on
	the Approvals page, but the request is for the CEO's decision, and copying every admin
	would put the farm's culling decisions in the inbox of whoever runs the server.
	"""
	from frappe.utils import validate_email_address

	names = frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent")
	if not names:
		return []
	rows = frappe.get_all(
		"User",
		filters={"name": ["in", list(set(names))], "enabled": 1, "user_type": "System User"},
		fields=["name", "email", "full_name"], order_by="name asc",
	)
	out = []
	for r in rows:
		if r.name in SKIP_USERS:
			continue
		email = validate_email_address((r.email or "").strip()) or None
		out.append({"user": r.name, "email": email, "full_name": r.full_name or r.name})
	return out


def outgoing_ready() -> bool:
	"""Is there an outgoing email account this site can send through?"""
	from frappe.email.doctype.email_account.email_account import EmailAccount

	try:
		return bool(EmailAccount.find_outgoing())
	except Exception:
		return False


def _scp():
	"""upande_scp's sender module, or None when that app is not on this site."""
	try:
		from upande_scp.serverscripts.reports import report_sender
	except Exception:
		return None
	return report_sender


def pick_sender(company=None) -> str | None:
	"""The address to send from: the least busy healthy outgoing account, else the company's
	SCP report account, else None (Frappe's default outgoing account). Never raises."""
	scp = _scp()
	if not scp:
		return None
	try:
		accounts = scp.account_rates().get("accounts") or []
		best = scp.suggest(accounts)
		for a in accounts:
			if a.get("name") == best and a.get("email_id"):
				return a["email_id"]
	except Exception:
		frappe.log_error(title="livestock email: could not rank the outgoing accounts")
	try:
		return scp.report_sender(company) or None
	except Exception:
		return None


def _send_queued_now(queue_name: str) -> None:
	"""Runs after the commit: send that one queue row now. Never raises (it runs inside commit)."""
	try:
		q = frappe.get_doc("Email Queue", queue_name)
		if q.status not in ("Not Sent", "Partially Sent"):
			return
		q.send()
	except Exception:
		frappe.log_error(title="livestock email: immediate send failed, left in the queue to retry",
		                 reference_doctype="Email Queue", reference_name=queue_name)
		try:
			frappe.db.commit()  # keep the queue row's status (Not Sent, retry +1) for the scheduler
		except Exception:
			pass


def deliver(emails, subject: str, message: str, reference_doctype=None, reference_name=None,
            company=None) -> dict:
	"""Queue the email in this transaction, from the least busy account, and send it the moment
	the transaction commits.

	Returns {"to": [emails], "sender": address or None, "sent": "now" | "queued" | None,
	"warning": str | None}: "now" once
	queued and set to go at the commit; None, with a warning, when no email could be made.
	Never raises: an email problem must not stop the approval it is about.
	"""
	emails = [e for e in dict.fromkeys(emails or []) if e]
	if not emails:
		return {"to": [], "sender": None, "sent": None, "warning": None}
	if not outgoing_ready():
		# Frappe cannot even queue an email without an outgoing account (it throws), so say so
		# plainly rather than leave an error in the log for every approval.
		return {"to": [], "sender": None, "sent": None,
		        "warning": _("No outgoing email account is set up on this site, so no email went. The request "
		                     "is on the Approvals page and in the bell; set up an outgoing Email Account to "
		                     "have it emailed.")}
	sender = pick_sender(company)
	log = frappe.local.message_log if isinstance(getattr(frappe.local, "message_log", None), list) else None
	logged = len(log) if log is not None else 0
	try:
		q = frappe.sendmail(recipients=emails, subject=subject, message=message, sender=sender,
		                    reference_doctype=reference_doctype, reference_name=reference_name,
		                    add_unsubscribe_link=0)
	except Exception:
		# frappe.throw also leaves its message for the desk to pop up as an error: drop it, the
		# step it is about succeeded and the warning below says what happened to the email.
		if log is not None:
			del log[logged:]
		frappe.log_error(title="livestock email: not queued", reference_doctype=reference_doctype,
		                 reference_name=reference_name)
		return {"to": [], "sender": sender, "sent": None,
		        "warning": _("The email could not be prepared (see the Error Log); the request is on the "
		                     "Approvals page and in the bell.")}
	name = getattr(q, "name", None)
	if not isinstance(name, str):
		return {"to": emails, "sender": sender, "sent": "queued", "warning": None}
	frappe.db.after_commit.add(lambda: _send_queued_now(name))
	return {"to": emails, "sender": sender, "sent": "now", "warning": None}
