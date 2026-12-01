# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Open a case for an animal leaving the farm."""

import frappe
from frappe import _
from frappe.utils import flt

from upande_livestock.serverscripts.common import backdate, claims, culling
from upande_livestock.serverscripts.common.envelope import as_dict, guard, run
from upande_livestock.serverscripts.common.vet import resolve_vet
from upande_livestock.serverscripts.culling.cull_evidence import cull_evidence


@frappe.whitelist()
def raise_cull(payload):
	"""Raise a departure, with the case for it frozen onto the record.

	The evidence is written down here and never recomputed. It is the argument
	that was made on the day, against the herd as it stood; a cow raised when
	she was bottom of the herd should not quietly stop being a candidate
	because two worse ones were bought in since.

	A PRODUCTIVE ANIMAL OR A GOOD GAINER IS NOT REFUSED. She may be lame, or
	bad-tempered, or the farm may need her space. The record says in as many
	words that she was performing, which is what somebody reviewing it needs to see — a block here would only teach
	people to raise the case under a different flow.
	"""

	def go():
		guard("Livestock Disposal")
		d = as_dict(payload)
		animal = (d.get("animal") or "").strip()
		flow = culling.assert_flow((d.get("flow") or "").strip())

		if not animal:
			frappe.throw(_("Select the animal."))
		if frappe.db.get_value("Animal", animal, "disabled"):
			frappe.throw(_("{0} has already left the farm.").format(animal))

		open_case = frappe.db.exists("Livestock Disposal", {
			"animal": animal, "docstatus": 0,
			"custom_review_status": ["not in", [culling.REJECTED, culling.POSTED]],
		})
		if open_case:
			frappe.throw(
				_("There is already an open case for {0} ({1}). Settle that one first.")
				.format(animal, open_case)
			)

		if flow == culling.MORTALITY and not d.get("death_cause"):
			frappe.throw(_("Say what she died of. A death with no cause cannot be counted."))

		cover = None
		if flow == culling.CLAIM:
			cover = claims.assert_insured(animal)

		evidence = cull_evidence(animal=animal)
		if evidence.get("error"):
			frappe.throw(evidence["error"])

		doc = frappe.new_doc("Livestock Disposal")
		doc.animal = animal
		doc.animal_name = evidence["name"]
		# The same backdating gate record_disposal applies: a past-dated case
		# posts a real sale or write-off, so it may only be raised while the
		# window is open, and is marked so its postings wait.
		disposal_date, is_backdated = backdate.resolve(d, "disposal_date")
		backdate.assert_allowed(is_backdated)
		if flow == culling.CLAIM and is_backdated:
			frappe.throw(_("An insurance claim cannot be backdated: the insurer is told what happened today."))
		doc.disposal_date = disposal_date
		backdate.stamp(doc, is_backdated)
		doc.disposal_type = _disposal_type(flow, d.get("death_cause"))
		doc.custom_cull_flow = flow
		doc.custom_review_status = culling.FIRST_GATE[flow]
		doc.custom_evidence = evidence["case"]
		doc.custom_death_cause = d.get("death_cause") or None
		doc.book_value = flt(evidence.get("book_value"))
		doc.reason_details = d.get("reason") or None
		doc.vet = resolve_vet(d)
		doc.custom_was_productive = 1 if evidence.get("was_productive") else 0
		if cover:
			doc.custom_sum_insured = flt(cover.get("sumInsured"))
		# Kaitet: a sale takes NO buyer or price here — the buyer is a Customer picked,
		# and the price settled, on the invoice screen after the CEO and the vet
		# (approve_cull). Mutara's screen may already know them: a buyer and a price
		# per kg (the exit weight optional; blank takes the latest weighing) are kept
		# when sent, and the disposal folds the per-kg price into its sale basis.
		# FARM-TYPE: never required here, so a dairy sale is raised without them.
		if flow == culling.SALE:
			doc.customer = d.get("customer") or None
			doc.buyer_name = d.get("buyer_name") or None
			doc.buyer_contact = d.get("buyer_contact") or None
			doc.price_per_kg = flt(d.get("price_per_kg")) or None
			doc.exit_weight_kg = flt(d.get("exit_weight_kg")) or None
			doc.sale_price = flt(d.get("sale_price")) or None
		if flow == culling.GIFT:
			doc.gifted_to = d.get("gifted_to") or None
			doc.gift_destination = d.get("gift_destination") or None
		doc.insert()

		return {
			"ok": True,
			"name": doc.name,
			"flow": flow,
			"status": doc.custom_review_status,
			"evidence": evidence["case"],
			"policy": evidence.get("policy"),
			"was_productive": bool(doc.custom_was_productive),
		}

	return run(go, "livestock raise_cull failed")


#: Which of the existing disposal types each flow and cause lands on. The types
#: pre-date this feature and STATUS_BY_DISPOSAL_TYPE in common/animal already
#: maps them onto the Animal's terminal status, so the flow chooses a type
#: rather than inventing a parallel vocabulary beside it.
_DEATH_TYPE = {
	"Disease — mastitis": "Died — Disease",
	"Disease — East Coast Fever": "Died — Disease",
	"Disease — other tick-borne": "Died — Disease",
	"Disease — other": "Died — Disease",
	"Injury / accident": "Died — Accident",
	"Predation": "Died — Accident",
	"Poisoning": "Died — Accident",
}


def _disposal_type(flow, cause):
	if flow == culling.SALE:
		return "Sold"
	if flow == culling.CLAIM:
		return "Condemned"
	if flow == culling.GIFT:
		return "Gifted"
	if flow == culling.DISPOSAL:
		return "Condemned"
	return _DEATH_TYPE.get(cause or "", "Died — Natural Causes")
