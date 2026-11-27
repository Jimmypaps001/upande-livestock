# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Who approved and signed what, and when, for a cull case (culling.TRAIL)."""

import frappe

from upande_livestock.serverscripts.common import culling, disposal_form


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
	return steps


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
		"rejected_reason": doc.get("custom_rejected_reason"),
		"trail": trail(doc),
	}
