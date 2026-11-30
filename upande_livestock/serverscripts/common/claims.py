# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The insurance claim of an insured animal being disposed of: one flow, one place.

An insured animal identified for disposal is a Claim case on the culling board
(`common/culling.py`, CLAIM_CHAIN). The claim itself is Upande Asset's own
**Insurance Claim**; nothing of it is reimplemented here:

* Route A -- a TOTAL LOSS claim for the SUM INSURED. Upande Asset will not approve a Total Loss
  until the Asset is scrapped, so settling a claim scraps her Asset first (the same ERPNext scrap
  a disposal posts), then approves the claim.
* Route B -- the insurer confirms she died. With NO salvage it is route A. With salvage she is
  sold for what she fetches (the sale steps of culling) and the claim is an IMPAIRMENT claim for
  SUM INSURED MINUS THE SALVAGE SALE: Upande Asset allows a sale with Impairment (the Asset is sold
  by the invoice, not scrapped), whereas Total Loss insists on a scrapped Asset and so cannot sit
  beside a sale. Amount claimed = sum insured - salvage, filled in here, never typed.

Upande Asset puts claims through a Workflow (Record -> Start Assessment -> Approve/Reject) whose
roles are Accounts'. The Livestock Accountant does not hold them, so after OUR role gate
(`culling.assert_claimer`) the transitions run privileged -- the same way cover is entered
(`insurance_cover`). Upande Asset's own validation (documents, accounts, scrapped asset) all apply.
"""

import json

import frappe
from frappe import _
from frappe.utils import escape_html, flt, get_url_to_form, getdate, today

from upande_livestock.serverscripts.common import asset_cover, culling

TOTAL_LOSS = "Total Loss"
IMPAIRMENT = "Impairment"
DECIDED = ("Approved", "Partly Settled", "Settled", "Closed")
DEAD_ENDS = ("Rejected", "Cancelled")
DEFAULT_INCIDENT = "Death / Mortality"


class _Privileged:
	"""Run Upande Asset's claim workflow as Administrator for the length of the block, then hand the user back."""

	def __enter__(self):
		self.user = frappe.session.user
		frappe.flags.livestock_claim_user = self.user
		frappe.set_user("Administrator")

	def __exit__(self, *exc):
		frappe.set_user(self.user)
		frappe.flags.livestock_claim_user = None
		return False


def privileged():
	return _Privileged()


def actor():
	return frappe.flags.get("livestock_claim_user") or frappe.session.user


# --- the figures ------------------------------------------------------------


def sum_insured(animal, on_date=None):
	"""What the policy insured her for, 0 when no cover. Asked of Upande Asset's own covering rows."""
	asset = frappe.db.get_value("Animal", animal, "asset_link")
	if not asset or not asset_cover.available():
		return 0.0
	from upande_asset.upande_asset.insurance.utils import get_covering_rows

	rows = [r for r in get_covering_rows(asset, on_date or today())
	        if r.status != "Cancelled" and r.row_status != "Removed"]
	if not rows:
		return 0.0
	return flt(max(rows, key=lambda r: getdate(r.end_date)).sum_insured)


def salvage_amount(case):
	"""What the salvage sale fetched: the invoice total the CEO approved, else the invoice's own."""
	if not case.get("custom_salvage"):
		return 0.0
	value = flt(case.get("custom_approved_value"))
	if value:
		return value
	if case.get("sales_invoice"):
		return flt(frappe.db.get_value("Sales Invoice", case.sales_invoice, "grand_total"))
	return flt(case.get("sale_price"))


def claim_amount(case):
	"""SUM INSURED minus the salvage sale. Never below zero."""
	insured = flt(case.get("custom_sum_insured")) or sum_insured(case.animal, case.disposal_date)
	return max(insured - salvage_amount(case), 0.0), insured


def treatment_for(case):
	"""Impairment when she was salvaged (a sale), Total Loss otherwise (the asset is scrapped)."""
	return IMPAIRMENT if case.get("custom_salvage") else TOTAL_LOSS


def incident_types():
	if not frappe.db.exists("DocType", "Insurance Incident Type"):
		return []
	return frappe.get_all("Insurance Incident Type", filters={"enabled": 1}, pluck="name", order_by="name")


def default_incident_type():
	names = incident_types()
	return DEFAULT_INCIDENT if DEFAULT_INCIDENT in names else (names[0] if names else None)


# --- insured? ---------------------------------------------------------------


def assert_insured(animal):
	"""A Claim case is for an animal under cover. Returns her cover (state, sumInsured, policy...)."""
	cover = asset_cover.cover_for_animal(animal)
	if cover["state"] == "unavailable":
		frappe.throw(_("Upande Asset's insurance is not installed on this site, so there is no claim to make."))
	if cover["state"] == "no_asset":
		frappe.throw(_("{0} is not on the fixed-asset register, so she cannot be insured or claimed for.").format(animal))
	if cover["state"] not in ("insured", "expiring"):
		frappe.throw(_("{0} is not under insurance cover ({1}). Use the Sale or Disposal route, or ask the "
		               "Livestock Accountant to put her under cover first.").format(animal, cover["state"]))
	return cover


# --- the claim --------------------------------------------------------------


def documents(raw):
	if isinstance(raw, str):
		raw = json.loads(raw or "[]")
	return [dict(r) for r in (raw or []) if isinstance(r, dict)]


def check_private(docs):
	"""Claim papers (a police abstract, a vet report) are never public files."""
	for d in docs or []:
		url = d.get("attachment")
		if url and not frappe.db.get_value("File", {"file_url": url}, "is_private"):
			frappe.throw(_("{0}: attach claim papers as private files.").format(d.get("document_name") or url))


def attach_to_claim(claim):
	"""Point each private file on the claim's documents at the claim it belongs to."""
	for row in claim.documents:
		if row.attachment:
			for name in frappe.get_all("File", filters={"file_url": row.attachment, "is_private": 1},
			                           or_filters=[["attached_to_doctype", "is", "not set"]], pluck="name"):
				frappe.db.set_value("File", name, {"attached_to_doctype": "Insurance Claim",
				                                   "attached_to_name": claim.name}, update_modified=False)


def missing_documents(claim_name):
	if not claim_name:
		return []
	return [r.document_name for r in frappe.get_all(
		"Insurance Claim Document", filters={"parent": claim_name, "parenttype": "Insurance Claim", "mandatory": 1},
		fields=["document_name", "attachment"]) if not r.attachment]


def raise_claim(case, incident_type=None, docs=None, notes=None):
	"""Draft the Upande Asset Insurance Claim for a case, with the amount worked out here.

	Returns (claim, missing documents). A claim whose mandatory papers are all attached is
	recorded (lodged) at once; one that is missing some stays a Draft until they are in.
	Refusals from Upande Asset (not covered, not insurance-required...) pass through in its words.
	"""
	amount, insured = claim_amount(case)
	if insured <= 0:
		frappe.throw(_("{0} has no sum insured on a running policy, so there is nothing to claim.").format(case.animal))
	if amount <= 0:
		frappe.throw(_("The salvage sale ({0}) covers the whole sum insured ({1}), so there is nothing left to claim.")
		             .format(frappe.format(salvage_amount(case), {"fieldtype": "Currency"}),
		                     frappe.format(insured, {"fieldtype": "Currency"})))
	asset = frappe.db.get_value("Animal", case.animal, "asset_link")
	company = frappe.db.get_value("Asset", asset, "company")
	treatment = treatment_for(case)
	claim = frappe.new_doc("Insurance Claim")
	claim.update({
		"company": company, "asset": asset, "incident_date": case.disposal_date, "reported_date": today(),
		"incident_type": incident_type or default_incident_type(), "loss_treatment": treatment,
		"amount_claimed": amount, "status": "Draft",
		"description": "<p>{0}</p>".format(escape_html(notes or case.get("reason_details") or "")),
	})
	for d in docs or []:
		if (d.get("document_name") or "").strip():
			claim.append("documents", {"document_name": d["document_name"].strip(), "mandatory": 0,
			                           "attachment": d.get("attachment"), "remarks": d.get("remarks")})
	frappe.db.savepoint("disposal_claim")
	with privileged():
		try:
			claim.flags.ignore_permissions = True
			claim.insert()
		except Exception:
			frappe.db.rollback(save_point="disposal_claim")
			raise
		attach_to_claim(claim)
		missing = missing_documents(claim.name)
		if not missing:
			from frappe.model.workflow import apply_workflow

			apply_workflow(claim, "Record")
	return frappe.get_doc("Insurance Claim", claim.name), missing


def scrap_for_claim(case):
	"""Total Loss: scrap her Asset before the claim can be approved. A no-op if it is scrapped already."""
	asset = frappe.db.get_value("Animal", case.animal, "asset_link")
	if not asset or frappe.db.get_value("Asset", asset, "status") == "Scrapped":
		return asset
	from upande_livestock.serverscripts.disposal.scrap_livestock_asset import _scrap_livestock_asset

	_scrap_livestock_asset(animal=case.animal, reason=_("Insurance claim"), scrapping_date=case.disposal_date)
	return asset


def decide(case, decision, amount=None, reason=None):
	"""The insurer's answer on the claim: approve (scrapping her first when it is a Total Loss) or reject.

	Walks Upande Asset's own workflow, so the claim ends submitted (Approved or Rejected) exactly as
	if Accounts had done it there. Returns the reloaded claim.
	"""
	from frappe.model.workflow import apply_workflow

	name = case.get("custom_insurance_claim")
	if not name or not frappe.db.exists("Insurance Claim", name):
		frappe.throw(_("No insurance claim has been raised for {0}.").format(case.animal))
	claim = frappe.get_doc("Insurance Claim", name)
	if claim.docstatus != 0:
		frappe.throw(_("Claim {0} has already been decided ({1}).").format(name, claim.status))
	if decision not in ("Approved", "Rejected"):
		frappe.throw(_("The insurer approves or rejects a claim."))
	if decision == "Rejected" and not (reason or "").strip():
		frappe.throw(_("Say why the insurer rejected the claim."))
	savepoint = "claim_decision"
	frappe.db.savepoint(savepoint)
	with privileged():
		try:
			if claim.status == "Draft":
				apply_workflow(claim, "Record")
				claim = frappe.get_doc("Insurance Claim", name)
			if claim.status == "Recorded":
				apply_workflow(claim, "Start Assessment")
				claim = frappe.get_doc("Insurance Claim", name)
			if decision == "Approved":
				if claim.loss_treatment == TOTAL_LOSS:
					scrap_for_claim(case)
				approved = flt(amount) or flt(claim.amount_approved) or flt(claim.net_claimable)
				if approved <= 0:
					frappe.throw(_("Enter the amount the insurer approved."))
				claim.amount_approved = approved
				claim.flags.ignore_permissions = True
				claim.save()
				apply_workflow(frappe.get_doc("Insurance Claim", name), "Approve")
			else:
				claim.rejection_reason = reason.strip()
				claim.flags.ignore_permissions = True
				claim.save()
				apply_workflow(frappe.get_doc("Insurance Claim", name), "Reject")
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			raise
	return frappe.get_doc("Insurance Claim", name)


# --- keeping the case in step with the claim --------------------------------


def case_of(claim_name):
	rows = frappe.get_all("Livestock Disposal", filters={"custom_insurance_claim": claim_name, "docstatus": ["<", 2]},
	                      pluck="name", limit=1)
	return frappe.get_doc("Livestock Disposal", rows[0]) if rows else None


def claim_changed(doc, method=None):
	"""Insurance Claim doc event: the claim moving on (here or in Upande Asset) moves its case."""
	try:
		sync_case(doc, method)
	except Exception:
		frappe.log_error(title="livestock claim case not synced")


def sync_case(claim, method=None):
	"""Move a CLAIMED case when its claim is decided or cancelled. Idempotent."""
	case = case_of(claim.name)
	if not case or case.custom_cull_flow != culling.CLAIM:
		return None
	status = "Cancelled" if method == "on_cancel" else claim.status
	by = actor()
	if case.custom_review_status != culling.CLAIMED:
		return None
	if claim.docstatus == 1 and status in DECIDED:
		nxt = culling.step_after(culling.CLAIM, culling.CLAIMED)
		from frappe.utils import now_datetime

		case.db_set({"custom_review_status": nxt, "custom_settled_by": by, "custom_settled_on": now_datetime()},
		            update_modified=False)
		ask_ceo_to_sign(case, claim)
		return nxt
	if status == "Rejected":
		case.db_set({"custom_review_status": culling.REJECTED,
		             "custom_rejected_reason": _("The insurer rejected the claim: {0}").format(
			             claim.rejection_reason or "")}, update_modified=False)
		culling.set_cull_tag(case.animal, False)
		return culling.REJECTED
	if status == "Cancelled":
		back = culling.DEATH_CONFIRMED if case.get("custom_death_confirmed_on") else culling.AWAITING_CLAIM
		case.db_set({"custom_review_status": back, "custom_insurance_claim": None, "custom_claim_by": None,
		             "custom_claim_on": None}, update_modified=False)
		return back
	return None


def ask_ceo_to_sign(case, claim):
	from upande_livestock.serverscripts.common import cull_mail, signing

	try:
		subject, body = cull_mail.claim_signature_request(case, {"status": claim.status,
		                                                         "amount_approved": claim.amount_approved})
		signing.request_signature(case, "custom_ceo_signature", culling.CEO_ROLE, subject, body)
	except Exception:
		frappe.log_error(title="livestock claim: CEO not asked to sign")


def claim_row(claim_name):
	"""The claim as the board and trail show it."""
	if not claim_name or not frappe.db.exists("Insurance Claim", claim_name):
		return None
	c = dict(frappe.db.get_value(
		"Insurance Claim", claim_name,
		["name", "status", "docstatus", "loss_treatment", "incident_type", "amount_claimed", "amount_approved",
		 "amount_received", "outstanding_amount", "insurer", "policy_number", "claim_journal_entry"], as_dict=True))
	c["missing_documents"] = missing_documents(claim_name)
	c["url"] = get_url_to_form("Insurance Claim", claim_name)
	return c


# --- a recorded death -------------------------------------------------------


def open_case_for_death(animal, cause, when, cover=None, remarks=None, vet=None):
	"""An insured animal died: put her death in front of the Accountant as a Claim case.

	There is one way to claim, the Claim case (route B): the death is confirmed and the Livestock
	Accountant raises the claim. An open Claim case for her is attached to (moved on from Awaiting
	Claim to Death Confirmed, cause and date written); otherwise one is opened at Death Confirmed.
	`cover` is her cover read BEFORE her Asset was scrapped. An uninsured animal gets no case (None).
	"""
	from frappe.utils import getdate, now_datetime

	existing = open_claim_case(animal)
	if existing:
		doc = frappe.get_doc("Livestock Disposal", existing)
		changes = {}
		if doc.custom_review_status == culling.AWAITING_CLAIM:
			changes = {"custom_review_status": culling.DEATH_CONFIRMED, "custom_death_cause": cause,
			           "disposal_date": getdate(when or today()), "custom_death_confirmed_by": frappe.session.user,
			           "custom_death_confirmed_on": now_datetime()}
		elif not doc.custom_death_cause:
			changes = {"custom_death_cause": cause}
		if changes:
			doc.db_set(changes, update_modified=False)
		return {"name": existing, "status": changes.get("custom_review_status", doc.custom_review_status),
		        "existing": True}

	cover = cover or asset_cover.cover_for_animal(animal)
	if cover.get("state") not in ("insured", "expiring"):
		return None
	doc = frappe.new_doc("Livestock Disposal")
	doc.update({
		"animal": animal, "animal_name": frappe.db.get_value("Animal", animal, "burn_name") or animal,
		"disposal_date": getdate(when or today()), "disposal_type": "Condemned",
		"custom_cull_flow": culling.CLAIM, "custom_review_status": culling.DEATH_CONFIRMED,
		"custom_evidence": _("Recorded dead ({0}); the insurer is to be claimed.").format(cause),
		"custom_death_cause": cause, "custom_sum_insured": flt(cover.get("sumInsured")),
		"reason_details": remarks or None, "vet": vet or None,
		"custom_death_confirmed_by": frappe.session.user, "custom_death_confirmed_on": now_datetime(),
	})
	doc.insert(ignore_permissions=True)
	return {"name": doc.name, "status": doc.custom_review_status, "existing": False}


def open_claim_case(animal):
	"""Her open Claim case (not rejected, not posted), if she has one."""
	return frappe.db.exists("Livestock Disposal", {
		"animal": animal, "docstatus": 0, "custom_cull_flow": culling.CLAIM,
		"custom_review_status": ["not in", [culling.REJECTED, culling.POSTED]],
	})
