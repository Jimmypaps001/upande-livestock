# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Signing, behind one small seam.

The culling flow needs four signatures (manager, CEO, accountant, security) on
the Disposal Approval Form. TODAY a signature is a Frappe Signature field: a PNG
drawn on the desk (a canvas), stored on the document as a data URL. That is a
drawn mark, not a legally certified e-signature -- ERPNext has no e-sign
feature of its own, and Frappe's Signature fieldtype is only that canvas.

Every place that asks for, records or checks a signature goes through the three
functions below and nowhere else, so a certified e-signature provider can be
plugged in later by changing THIS module (request -> send the document to the
provider; record -> store the provider's receipt/certificate reference beside the
field; verify -> check the provider's proof) without touching the flow.

    request_signature(doc, field, role, subject, message)
        ask the people holding `role` to sign `field` on `doc` (today: an email
        sent at once and a bell entry with a link; a provider would start an
        envelope here).
    record_signature(doc, field, signature, user=None)
        store a signature the signer has made, as that user; returns who/when.
    verify(doc, field)
        True when the field holds a well formed signature (today: a PNG data
        URL; a provider would check its proof of who signed and that the
        document did not change after).
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

PROVIDER = "frappe-signature-field"
PREFIX = "data:image/"


def is_signature(value) -> bool:
	return isinstance(value, str) and value.startswith(PREFIX) and ";base64," in value and len(value) > 120


def verify(doc, field: str) -> bool:
	return is_signature(doc.get(field))


def record_signature(doc, field: str, signature: str, user: str | None = None) -> dict:
	"""Write `signature` onto `field` of `doc` (a saved document) as `user`."""
	if not is_signature(signature):
		frappe.throw(_("Draw your signature in the box before signing."))
	user = user or frappe.session.user
	doc.db_set(field, signature, update_modified=False)
	doc.set(field, signature)
	return {"signed_by": user, "signed_on": now_datetime(), "provider": PROVIDER}


def request_signature(doc, field: str, role: str, subject: str, message: str) -> dict:
	"""Tell the holders of `role` that `field` on `doc` waits for them.

	Each gets a bell entry, and an email that leaves the moment this request's
	transaction commits (common/notify_mail: no waiting for the queue; a mail
	failure never undoes the step that asked). Returns
	{"told": users, "emailed": addresses, "warning": sentence or None}; the
	warning says why nobody could be emailed now (no holder with an email
	address, no outgoing email account), for the desk to show.

	Raises when nobody holds the role, because a request nobody can answer is a
	case that would stall in silence.
	"""
	from upande_livestock.serverscripts.common import notify_mail

	people = notify_mail.holders(role)
	if not people:
		frappe.throw(_("No user holds the {0} role, so there is nobody to ask. Give the role to the "
		               "person who signs, then try again.").format(role))
	users = [p["user"] for p in people]
	for u in users:
		frappe.get_doc({
			"doctype": "Notification Log", "for_user": u, "type": "Alert", "subject": subject,
			"email_content": message, "document_type": doc.doctype, "document_name": doc.name,
		}).insert(ignore_permissions=True)
	emails = [p["email"] for p in people if p["email"]]
	if not emails:
		return {"told": users, "emailed": [], "warning": _(
			"No {0} has an email address on their user, so no email went. They see it in the bell and on "
			"the Approvals page; add an email address to their user to have it emailed.").format(role)}
	sent = notify_mail.deliver(emails, subject, message, doc.doctype, doc.name)
	return {"told": users, "emailed": sent["to"], "warning": sent["warning"]}
