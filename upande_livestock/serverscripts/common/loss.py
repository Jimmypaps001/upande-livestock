# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The insurance gate on a plain sale, and who may change the accounts settings.

(The module keeps its name from last week's "loss" screens, which are now ONE flow: the Claim
route of culling, `common/claims.py`.)

THE SALE WAITS FOR THE CLAIM. Livestock Settings "Sale of an insured animal waits for" says how
far an animal's open insurance claim must have got before a Sold disposal may be submitted:
Nothing, Claim recorded (anything past Draft) or Insurer approved. The check is
`sale_gate_message`, called from LivestockDisposal.before_submit and from the draft invoice, so
it binds the desk, the phone and the API alike. A Rejected or Cancelled claim never blocks: the
insurer has said no and the farm may sell. A claim case's own salvage sale is not held by its
own claim (it is the other half of the same claim).
"""

import frappe
from frappe import _

NOTHING = "Nothing"
RECORDED = "Claim recorded"
APPROVED = "Insurer approved"
DEFAULT_GATE = RECORDED

# Claim statuses that satisfy each requirement.
PAST_DRAFT = ("Recorded", "Under Assessment", "Approved", "Partly Settled", "Settled", "Closed")
APPROVED_OR_BEYOND = ("Approved", "Partly Settled", "Settled", "Closed")
DEAD_ENDS = ("Rejected", "Cancelled")

ACCOUNTS_ROLES = ("Accounts Manager", "System Manager")
ACCOUNTS_FIELDS = ("sale_waits_for", "sale_invoice_alert_roles")


def required_status():
	value = frappe.db.get_single_value("Livestock Settings", "sale_waits_for")
	return value if value in (NOTHING, RECORDED, APPROVED) else DEFAULT_GATE


def assert_may_change_accounts(fieldnames):
	"""Only Accounts Manager or System Manager may change the accounts fields."""
	if not set(fieldnames) & set(ACCOUNTS_FIELDS):
		return
	if frappe.session.user == "Administrator" or set(frappe.get_roles()) & set(ACCOUNTS_ROLES):
		return
	frappe.throw(
		_("Only an Accounts Manager or System Manager may change {0}.").format(
			", ".join(frappe.get_meta("Livestock Settings").get_label(f) for f in ACCOUNTS_FIELDS if f in fieldnames)
		),
		frappe.PermissionError,
	)


def claim_meets(status, requirement=None):
	requirement = requirement or required_status()
	if requirement == NOTHING:
		return True
	if status in DEAD_ENDS:
		return True
	if requirement == APPROVED:
		return status in APPROVED_OR_BEYOND
	return status in PAST_DRAFT


def claim_state(claim):
	if not claim or not frappe.db.exists("Insurance Claim", claim):
		return None
	return frappe.db.get_value("Insurance Claim", claim, "status")


def sale_gate_message(animal, exclude_case=None):
	"""Why this animal may not be sold yet, or None when she may.

	Only an animal with an OPEN claim case (a Claim-flow Livestock Disposal not yet posted) is
	held; a sale with no claim behind it is never blocked.
	"""
	requirement = required_status()
	if requirement == NOTHING:
		return None
	filters = {"animal": animal, "docstatus": 0, "custom_insurance_claim": ["is", "set"]}
	if exclude_case:
		filters["name"] = ["!=", exclude_case]
	rows = frappe.get_all("Livestock Disposal", filters=filters, pluck="custom_insurance_claim",
	                      order_by="creation desc", limit=1)
	claim = rows[0] if rows else None
	if not claim:
		return None
	status = claim_state(claim)
	if status is None or claim_meets(status, requirement):
		return None
	return _("{0} cannot be sold yet: insurance claim {1} is {2}, and the sale waits for it to be {3}. "
	         "Accounts moves the claim on in Upande Asset.").format(
		animal, claim, status, _("recorded") if requirement == RECORDED else _("approved by the insurer"))
