# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Post an approved cull: move her out, retire her, settle the asset."""

import frappe
from frappe import _

from upande_livestock.serverscripts.common import asset_cover, claims, culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard, run
from upande_livestock.serverscripts.common.events import new_livestock_event


@frappe.whitelist()
def post_cull(payload):
	"""Execute the departure. This is the irreversible step.

	Order matters, and it is: MOVE HER FIRST, THEN SUBMIT. The move is a
	Livestock Event whose processor refuses a herd change on an animal that is
	no longer active, and submitting the Disposal is what retires her. Posting
	first would leave her disabled inside her old herd, which is exactly the
	state the holding herd exists to prevent.

	The Disposal's own on_submit does the asset posting and the retirement; none
	of that is repeated here. What this adds is the move, the status, and — for
	a death on an insured animal — its Claim case.
	"""

	def go():
		guard("Livestock Disposal")
		d = as_dict(payload)
		name = (d.get("case") or "").strip()
		if not frappe.db.exists("Livestock Disposal", name):
			frappe.throw(_("{0} is not a cull case.").format(name))

		doc = frappe.get_doc("Livestock Disposal", name)
		culling.assert_at(doc, {culling.APPROVED}, "posted")
		if doc.docstatus != 0:
			frappe.throw(_("{0} has already been posted.").format(name))

		return post_case(doc, d.get("operator"))

	return run(go, "livestock post_cull failed")


def post_case(doc, operator=None, signed=False):
	"""Execute the departure of an approved case (post_cull, and the CEO's signing of a sale).

	`signed` is True only from sign_disposal_form: a sale is posted by the CEO's
	signature on the disposal form and by nothing else.
	"""
	flow = culling.assert_flow(doc.custom_cull_flow)
	if flow in culling.PROPOSED and not signed and not doc.get("custom_is_backdated"):
		frappe.throw(_("A sale or an insurance disposal is posted when the CEO signs, not before."))
	if not signed:
		culling.assert_may_post(flow)
	needs = culling.requires(flow)
	if needs["cause"] and not doc.custom_death_cause:
		frappe.throw(_("Say what she died of before posting it."))
	if needs["price"] and not (doc.sale_price and (doc.customer or doc.buyer_name)):
		frappe.throw(_("A sale needs a buyer and a price before it can be posted."))
	if flow == culling.GIFT and not doc.gifted_to:
		frappe.throw(_("Say who she was given to. A gift with no recipient is a loss."))

	herd_before = frappe.db.get_value("Animal", doc.animal, "current_herd")
	# Her cover is read now: posting scraps her Asset, and a scrapped Asset shows no cover.
	cover = asset_cover.cover_for_animal(doc.animal) if flow == culling.MORTALITY else None
	moved = _move_to_cull_herd(doc, herd_before, operator)

	doc.flags.cull_posting = True
	doc.submit()  # posts the asset and retires the animal
	# Withdrawal warnings are raised by the disposal's validate; a sale posted
	# from the cull flow must say them too, not only record_disposal.
	warnings = list(doc.flags.get("warnings") or [])
	doc.db_set("custom_review_status", culling.POSTED, update_modified=False)

	claim = _claim_for(doc, cover) if flow == culling.MORTALITY else None

	return {
		"ok": True,
		"name": doc.name,
		"status": culling.POSTED,
		"animal": doc.animal,
		"animal_status": frappe.db.get_value("Animal", doc.animal, "status"),
		"herd_before": herd_before,
		"herd_now": frappe.db.get_value("Animal", doc.animal, "current_herd"),
		"movement": moved,
		"sales_invoice": doc.get("sales_invoice"),
		"journal_entry": doc.get("writeoff_journal_entry"),
		"claim": claim,
		"warnings": warnings,
	}


def _move_to_cull_herd(doc, herd_before, operator):
	"""Walk her into the holding herd, unless she is already standing in it."""
	herd = culling.ensure_cull_herd()
	if herd_before == herd:
		return None
	move = new_livestock_event(
		{"animal": doc.animal, "operator": operator,
		 "event_date": doc.disposal_date,
		 "remarks": _("{0} — {1}").format(doc.custom_cull_flow, doc.disposal_type)},
		"Movement",
	)
	move.new_herd = herd
	move.current_herd = herd_before or ""
	# Part of posting the cull, not a Movement the operator chose to record.
	move.flags.ignore_event_enabled = True
	move.insert()
	move.submit()
	return move.name


def _claim_for(doc, cover):
	"""A covered death goes to the Accountant as a Claim case, awaiting the claim to be raised.

	One way to claim: the Claim case. Nothing is drafted on a legacy Livestock Insurance Claim. An
	uninsured animal opens nothing.
	"""
	try:
		return claims.open_case_for_death(
			doc.animal, doc.get("custom_death_cause") or doc.disposal_type, doc.disposal_date,
			cover=cover, remarks=doc.get("reason_details"), vet=doc.get("vet"))
	except Exception:
		frappe.log_error(message=frappe.get_traceback(), title="Livestock insurance claim error")
		frappe.msgprint(
			_("The death was recorded but its insurance claim case could not be opened. "
			  "Raise it from the Culling screen."),
			alert=True, indicator="orange",
		)
		return None
