# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Livestock CEO signs the disposal form; the animal leaves for good."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from upande_livestock.serverscripts.common import culling, disposal_form, signing
from upande_livestock.serverscripts.common.envelope import as_dict, guard_write, run
from upande_livestock.serverscripts.culling.post_cull import post_case


@frappe.whitelist()
def sign_disposal_form(payload):
	"""payload: case, signature, operator.

	Records the CEO's signature on the Delivery Note, submits it (it is only
	allowed when the invoice is paid), then posts the departure with the same
	logic as every other cull: she moves to the Culled herd, the Disposal is
	submitted (status final, animal disabled, asset sold -- the invoice already
	sold it), and the case is Posted. All in one transaction: a failure leaves
	the case waiting for the signature, the animal still on the farm.
	"""

	def go():
		guard_write("Livestock Disposal")
		culling.assert_ceo()
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))
		doc = frappe.get_doc("Livestock Disposal", name)
		culling.assert_at(doc, {culling.AWAITING_SIGNATURE}, "signed")
		if doc.custom_cull_flow == culling.CLAIM and not doc.get("custom_salvage"):
			return _sign_claim_disposal(doc, d)
		if doc.custom_cull_flow == culling.CLAIM:
			_assert_claim_raised(doc)
		if not doc.custom_delivery_note:
			frappe.throw(_("The delivery note has not been made yet."))

		dn = frappe.get_doc("Delivery Note", doc.custom_delivery_note)
		if not signing.verify(dn, "custom_manager_signature"):
			frappe.throw(_("The manager has not signed the form yet."))
		state = disposal_form.invoice_state(doc.sales_invoice)
		if not state["paid"]:
			frappe.throw(_("Invoice {0} is not paid.").format(doc.sales_invoice))

		got = signing.record_signature(dn, "custom_ceo_signature", d.get("signature"))
		disposal_form.refresh_accountant(dn)
		dn.db_set({k: dn.get(k) for k in ("custom_amount_paid", "custom_receipt_number", "custom_payment_mode",
		                                  "custom_bank_deposited", "custom_accountant_date")
		           if dn.get(k) not in (None, "")}, update_modified=False)
		dn.db_set("custom_ceo_name", disposal_form.user_name(frappe.session.user), update_modified=False)
		dn.reload()
		dn.flags.ignore_permissions = True
		dn.flags.ignore_mandatory = True  # see disposal_flow.make_delivery_note
		if dn.docstatus == 0:
			if dn.get("letter_head") and not frappe.db.exists("Letter Head", dn.letter_head):
				dn.letter_head = None  # as in disposal_flow.make_delivery_note
			dn.submit()

		doc.db_set({"custom_ceo_signed_by": frappe.session.user, "custom_ceo_signed_on": got["signed_on"]},
		           update_modified=False)
		doc.reload()
		out = post_case(doc, _operator(doc, d.get("operator")), signed=True)
		out["delivery_note"] = dn.name
		return out

	return run(go, "livestock sign_disposal_form failed")


def _assert_claim_raised(doc):
	"""A salvaged case is not signed away before the insurer has been claimed for the rest."""
	from upande_livestock.serverscripts.common import claims

	amount, _insured = claims.claim_amount(doc)
	if amount > 0 and not doc.get("custom_insurance_claim"):
		frappe.throw(_("The Livestock Accountant has not raised the insurance claim for the sum insured "
		               "less the salvage sale yet."))


def _sign_claim_disposal(doc, d):
	"""An insured animal disposed of with no sale: no buyer, nothing delivered, so no delivery note.

	The CEO signs the disposal record itself (a Signature field on the Livestock Disposal, through
	the same signing seam), and only once the insurer has decided the claim and her Asset is scrapped.
	"""
	from upande_livestock.serverscripts.common import claims

	claim = doc.get("custom_insurance_claim")
	status = frappe.db.get_value("Insurance Claim", claim, ["docstatus", "status"], as_dict=True) if claim else None
	if not status or status.docstatus != 1 or status.status not in claims.DECIDED:
		frappe.throw(_("The insurer has not approved the claim yet, so the disposal record cannot be signed."))
	got = signing.record_signature(doc, "custom_ceo_signature", d.get("signature"))
	doc.db_set({"custom_ceo_signed_by": frappe.session.user, "custom_ceo_signed_on": got["signed_on"]},
	           update_modified=False)
	doc.reload()
	out = post_case(doc, _operator(doc, d.get("operator")), signed=True)
	out["delivery_note"] = None
	return out


def _operator(doc, named):
	"""The Employee her move to the Culled herd is recorded against.

	Whoever was named, else the CEO's own Employee; a CEO is often not on the payroll
	system, so then the manager who agreed the sale (or sent it) stands in, because a
	Livestock Event must carry an operator.
	"""
	from upande_livestock.serverscripts.common.employee import current_employee

	if named:
		return named
	if current_employee():
		return None
	for user in (doc.get("custom_approved_by"), doc.get("custom_sent_by")):
		emp = user and frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")
		if emp:
			return emp
	return None
