# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Who approved and signed what, and when, for a cull case (culling.TRAIL)."""

import frappe

from upande_livestock.serverscripts.common import claims, culling, disposal_form


def trail(case):
	"""The steps of one case that have happened, oldest first. `case` is a name or a document."""
	doc = frappe.get_doc("Livestock Disposal", case) if isinstance(case, str) else case
	steps = []
	for label, who, when in culling.TRAIL:
		on = doc.get(when)
		if on:
			by = doc.get(who)
			steps.append({"label": label, "by": by, "by_name": _name(who, by), "on": str(on)})
	steps.sort(key=lambda r: r["on"])
	if doc.get("custom_cull_flow") == culling.CLAIM and doc.get("custom_review_status") == culling.POSTED \
	        and doc.get("custom_ceo_signed_on"):
		# History reads how she went: disposed, and salvaged if she was sold for what she fetched.
		steps.append({"label": outcome(doc), "by": doc.get("custom_ceo_signed_by"),
		              "by_name": _name("custom_ceo_signed_by", doc.get("custom_ceo_signed_by")),
		              "on": str(doc.get("custom_ceo_signed_on"))})
	return steps


def outcome(doc):
	"""The animal's last line in the history of an insurance disposal."""
	return "Culled \u2013 disposed \u2013 salvaged" if doc.get("custom_salvage") else "Culled \u2013 disposed"


def _name(field, value):
	if not value:
		return None
	if field == "vet":
		return frappe.db.get_value("Livestock Vet", value, "vet_name") or value
	return disposal_form.user_name(value)


def summary(doc):
	"""The case as the Culling page and the animal page read it."""
	state = disposal_form.invoice_state(doc.get("sales_invoice")) if doc.get("sales_invoice") else None
	return {
		"name": doc.name, "animal": doc.animal, "flow": doc.custom_cull_flow, "status": doc.custom_review_status,
		"sales_invoice": doc.get("sales_invoice"), "invoice": state,
		"delivery_note": doc.get("custom_delivery_note"),
		"approved_value": doc.get("custom_approved_value"),
		"salvage": bool(doc.get("custom_salvage")), "sum_insured": doc.get("custom_sum_insured"),
		"claim": claims.claim_row(doc.get("custom_insurance_claim")),
		"outcome": outcome(doc) if doc.get("custom_cull_flow") == culling.CLAIM
		           and doc.get("custom_review_status") == culling.POSTED else None,
		"rejected_reason": doc.get("custom_rejected_reason"),
		"trail": trail(doc),
	}
