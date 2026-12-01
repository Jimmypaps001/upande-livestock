# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Everything leaving the farm, and who each case is waiting on."""

import frappe
from frappe.utils import flt

from upande_livestock.serverscripts.common import claims, cull_trail, culling, disposal_form, thumbs
from upande_livestock.serverscripts.common.gain import weights_for_many
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run

#: Who has to act next, said in the words the farm uses rather than a status
#: code. A queue that says "Awaiting Approval" to the vet and to the manager
#: alike is a queue neither of them checks.
WAITING_ON = {
	culling.DRAFT: "the manager (to send it)",
	culling.AWAITING_CEO: "the CEO",
	culling.AWAITING_VET: "the vet",
	culling.AWAITING_APPROVAL: "the manager (buyer and invoice)",
	culling.AWAITING_VALUE: "the CEO (sale value)",
	culling.AWAITING_PAYMENT: "accounts (payment)",
	culling.AWAITING_SIGNATURE: "the CEO (signature)",
	culling.AWAITING_CLAIM: "the accountant (claim the insurer)",
	culling.CLAIMED: "the insurer (accountant records the decision)",
	culling.DEATH_CONFIRMED: "the manager (salvage) or the accountant (claim)",
	culling.APPROVED: "posting",
}

OPEN = culling.OPEN


@frappe.whitelist()
def cull_board(payload=None):
	"""The open cases, the animals flagged for review, and what left recently.

	Three lists in one call because they are one screen and one decision: a
	marked cow with no case is work not yet started, an open case is work
	half-done, and the recent departures are what the farm has to show for it.
	Split across three endpoints they arrive at three different moments and the
	page flickers through states that never coexisted.
	"""

	def go():
		guard_read("Livestock Disposal")
		d = as_dict(payload)
		limit = min(int(d.get("limit") or 50), 200)

		cases = frappe.db.sql(
			"""SELECT d.name, d.animal, d.animal_name, d.disposal_date, d.disposal_type,
			          d.custom_cull_flow AS flow, d.custom_review_status AS status,
			          d.custom_evidence AS evidence, d.custom_was_productive AS was_productive,
			          d.custom_death_cause AS death_cause, d.custom_vet_verdict AS vet_verdict,
			          d.custom_vet_on AS vet_on, d.sale_price, d.buyer_name,
			          d.customer, d.sale_price_basis AS price_basis, d.sale_weight_kg AS weight_kg,
			          d.sale_rate AS rate, d.sale_payment_terms AS payment_terms,
			          d.sale_mode_of_payment AS mode_of_payment,
			          d.price_per_kg, d.exit_weight_kg,
			          d.buyer_contact, d.gift_destination, d.gifted_to,
			          d.sales_invoice, d.custom_delivery_note AS delivery_note,
			          d.custom_approved_value AS approved_value,
			          d.custom_insurance_claim AS claim, d.custom_salvage AS salvage,
			          d.custom_sum_insured AS sum_insured,
			          a.current_herd AS herd
			   FROM `tabLivestock Disposal` d
			   LEFT JOIN `tabAnimal` a ON a.name = d.animal
			   WHERE d.docstatus = 0 AND d.custom_review_status IN %(open)s
			   ORDER BY d.disposal_date DESC, d.creation DESC
			   LIMIT %(limit)s""",
			{"open": OPEN, "limit": limit}, as_dict=True,
		)
		latest = weights_for_many([c["animal"] for c in cases], birth=False) if cases else {}
		for c in cases:
			c["waiting_on"] = WAITING_ON.get(c["status"], "nobody")
			c["sale_price"] = flt(c["sale_price"])
			c["was_productive"] = bool(c["was_productive"])
			c["invoice"] = disposal_form.invoice_state(c["sales_invoice"]) if c["sales_invoice"] else None
			c["trail"] = cull_trail.trail(c["name"])
			c["salvage"] = bool(c["salvage"])
			c["sum_insured"] = flt(c["sum_insured"])
			c["claim_info"] = claims.claim_row(c["claim"]) if c["claim"] else None
			if c["flow"] == culling.CLAIM and (
					c["status"] in (culling.AWAITING_CLAIM, culling.DEATH_CONFIRMED) or c["salvage"]):
				amount, _insured = claims.claim_amount(frappe._dict(
					animal=c["animal"], disposal_date=c["disposal_date"], custom_sum_insured=c["sum_insured"],
					custom_salvage=c["salvage"], custom_approved_value=c["approved_value"],
					sales_invoice=c["sales_invoice"], sale_price=c["sale_price"]))
				c["claim_amount"] = amount
			# Kaitet's sale basis is the source of truth; Mutara's per-kg names mirror it.
			per_kg = c["price_basis"] == "Per kg"
			c["price_per_kg"] = flt(c["rate"]) if per_kg and flt(c["rate"]) else flt(c["price_per_kg"])
			c["exit_weight_kg"] = flt(c["weight_kg"]) or flt(c["exit_weight_kg"])
			# The weighing a sale falls back on when no exit weight is set.
			points = latest.get(c["animal"]) or []
			c["latest_weight_kg"] = points[-1][1] if points else None

		flagged = frappe.db.sql(
			"""SELECT a.name, a.burn_name, a.current_herd AS herd,
			          a.custom_cull_reason AS reason, a.custom_cull_marked_on AS marked_on,
			          a.custom_cull_marked_by AS marked_by
			   FROM `tabAnimal` a
			   WHERE a.custom_cull_candidate = 1 AND a.disabled = 0
			     AND NOT EXISTS (
			         SELECT 1 FROM `tabLivestock Disposal` d
			         WHERE d.animal = a.name AND d.docstatus = 0
			           AND d.custom_review_status IN %(open)s)
			   ORDER BY a.custom_cull_marked_on DESC
			   LIMIT %(limit)s""",
			{"open": OPEN, "limit": limit}, as_dict=True,
		)

		recent = frappe.db.sql(
			"""SELECT d.name, d.animal, d.animal_name, d.disposal_date, d.disposal_type,
			          d.custom_cull_flow AS flow, d.custom_death_cause AS death_cause,
			          d.sale_price, d.sales_invoice, d.writeoff_journal_entry AS journal_entry,
			          c.name AS claim, c.status AS claim_status,
			          c.claimed_amount, c.payout_amount
			   FROM `tabLivestock Disposal` d
			   LEFT JOIN `tabLivestock Insurance Claim` c
			          ON c.disposal = d.name AND c.docstatus < 2
			   WHERE d.docstatus = 1
			   ORDER BY d.disposal_date DESC, d.creation DESC
			   LIMIT %(limit)s""",
			{"limit": limit}, as_dict=True,
		)
		for r in recent:
			r["sale_price"] = flt(r["sale_price"])

		return {
			"ok": True,
			"animals": _animals_on_the_farm(),
			"cases": cases,
			"flagged": flagged,
			"recent": recent,
			"counts": {
				"awaiting_ceo": sum(1 for c in cases if c["status"] in (
					culling.AWAITING_CEO, culling.AWAITING_VALUE, culling.AWAITING_SIGNATURE)),
				"awaiting_payment": sum(1 for c in cases if c["status"] == culling.AWAITING_PAYMENT),
				"awaiting_vet": sum(1 for c in cases if c["status"] == culling.AWAITING_VET),
				"awaiting_approval": sum(
					1 for c in cases if c["status"] == culling.AWAITING_APPROVAL),
				"ready_to_post": sum(1 for c in cases if c["status"] == culling.APPROVED),
				"claims": sum(1 for c in cases if c["status"] in (
					culling.AWAITING_CLAIM, culling.CLAIMED, culling.DEATH_CONFIRMED)),
				"flagged": len(flagged),
			},
		}

	return run(go, "livestock cull_board failed")


def _animals_on_the_farm():
	"""Who can still be culled: the animals that are still here.

	Served with the board rather than fetched separately so the search box is
	never a list of animals that have already left — which is what a page that
	loaded its own roster once and never again eventually becomes.
	"""
	rows = frappe.get_all(
		"Animal",
		filters={"disabled": 0, "status": "Active"},
		fields=["name", "burn_name", "sex", "current_herd", "breed", "date_of_birth", "image"],
		order_by="name",
		limit=2000,
	)
	for r in rows:
		r["thumb"] = thumbs.existing_thumb(r["image"]) if r.get("image") else None
	return rows
