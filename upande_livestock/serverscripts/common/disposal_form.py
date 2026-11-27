# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The Disposal Approval Form: what it holds, where it is fetched from, how it is filled.

The farm signs a paper form for every animal it sells. This is that form, kept on
the ERPNext Delivery Note raised from the sale's Sales Invoice (the Delivery Note
is the document that says "these goods left"), and printed from it with the
"Disposal Approval Form" Print Format.

Nothing on it is retyped. Every line is fetched from what the system already
knows, once, when the Delivery Note is generated (`fill`):

    cow name, burn number, ear tag     Animal (burn_name, book_number, tag_number)
    date of joining the herd           Animal acquisition (or birth) date
    cost of acquisition                Animal purchase value, else the Asset's gross amount
    lactation status                   Animal parity, reproductive status and days in milk
    lactation / weekly average yield   the herd's yield per cow (see `finance`)
    health status, deformities         open Health Cases on the animal; deformities default None
    reason for disposal                the case's reason, else the evidence frozen at raising
    recommended / bid / approved value book value, the price agreed with the buyer, the invoice total
    buyer name                         the Customer on the invoice
    manager, CEO                       the people who signed (names) and the signatures they drew
    accountant block                   the Payment Entry that settled the invoice
    security block                     filled at the gate (number of cows defaults to the quantity)

`key_stats` and `finance` are also what the CEO sees in the "Culling proposal" email and on the
Approvals page, so the figures on the page, in the email and on the form cannot disagree.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate, today

MODULE = "Upande Livestock"
SECTION = "custom_disposal_form_section"

#: The signatures on the form (Frappe Signature fields: a PNG drawn on the desk,
#: stored as a data URL on the document).
SIGNATURES = (
	"custom_manager_signature",
	"custom_ceo_signature",
	"custom_accountant_signature",
	"custom_security_signature",
)

SHOW = "eval:doc.custom_livestock_disposal"


def _f(fieldname, label, fieldtype, after, **kw):
	spec = {
		"fieldname": fieldname, "label": label, "fieldtype": fieldtype,
		"insert_after": after, "depends_on": SHOW, "module": MODULE,
	}
	spec.update(kw)
	return spec


def delivery_note_fields():
	"""The custom fields the form adds to Delivery Note, in form order.

	Declared here and merged into custom_fields.field_spec(), so a fresh site, a
	reset and a migrate all converge on the same shape.
	"""
	ro = {"read_only": 1}
	rows = [
		_f(SECTION, "Disposal Approval Form", "Section Break", "instructions", collapsible=1),
		_f("custom_livestock_disposal", "Livestock Disposal", "Link", SECTION,
		   options="Livestock Disposal", read_only=1, no_copy=1),
		_f("custom_cow_name", "Name of Cow", "Data", "custom_livestock_disposal", **ro),
		_f("custom_burn_number", "Burn Number", "Data", "custom_cow_name", **ro),
		_f("custom_ear_tag", "Ear Tag Number", "Data", "custom_burn_number", **ro),
		_f("custom_joined_herd_on", "Date of Joining Herd", "Date", "custom_ear_tag", **ro),
		_f("custom_acquisition_cost", "Cost of Acquisition (Kshs)", "Currency", "custom_joined_herd_on", **ro),
		_f("custom_form_cb1", None, "Column Break", "custom_acquisition_cost"),
		_f("custom_lactation_avg_yield", "Lactation Average Yield", "Data", "custom_form_cb1", **ro),
		_f("custom_lactation_status", "Lactation Status", "Data", "custom_lactation_avg_yield", **ro),
		_f("custom_weekly_avg_yield", "Weekly Average Yield", "Data", "custom_lactation_status", **ro),
		_f("custom_health_status", "Health Status", "Small Text", "custom_weekly_avg_yield"),
		_f("custom_deformities", "Deformities", "Small Text", "custom_health_status"),
		_f("custom_disposal_reason", "Reason for Recommending Disposal", "Small Text", "custom_deformities"),
		_f("custom_form_sb2", None, "Section Break", "custom_disposal_reason"),
		_f("custom_recommended_value", "Recommended Disposal Value (Kshs)", "Currency", "custom_form_sb2"),
		_f("custom_bid_value", "Bid Value (Kshs)", "Currency", "custom_recommended_value", **ro),
		_f("custom_form_cb2", None, "Column Break", "custom_bid_value"),
		_f("custom_buyer_name", "Buyer Name", "Data", "custom_form_cb2", **ro),
		_f("custom_approved_value", "Approved Value (Kshs)", "Currency", "custom_buyer_name", **ro),
		_f("custom_form_sb3", "Signatures", "Section Break", "custom_approved_value"),
		_f("custom_manager_name", "Manager's Name", "Data", "custom_form_sb3", **ro),
		_f("custom_manager_signature", "Manager's Signature", "Signature", "custom_manager_name"),
		_f("custom_form_cb3", None, "Column Break", "custom_manager_signature"),
		_f("custom_ceo_name", "Approved By (Director / CEO)", "Data", "custom_form_cb3", **ro),
		_f("custom_ceo_signature", "Director / CEO Signature", "Signature", "custom_ceo_name"),
		_f("custom_form_sb4", "To Be Filled by Accountant", "Section Break", "custom_ceo_signature"),
		_f("custom_amount_paid", "Amount Paid (Kshs)", "Currency", "custom_form_sb4"),
		_f("custom_payment_mode", "Mode of Payment", "Data", "custom_amount_paid"),
		_f("custom_accountant_name", "Accountant", "Data", "custom_payment_mode"),
		_f("custom_accountant_signature", "Accountant's Signature", "Signature", "custom_accountant_name"),
		_f("custom_form_cb4", None, "Column Break", "custom_accountant_signature"),
		_f("custom_receipt_number", "Receipt Number", "Data", "custom_form_cb4"),
		_f("custom_bank_deposited", "Bank Deposited", "Data", "custom_receipt_number"),
		_f("custom_accountant_date", "Date", "Date", "custom_bank_deposited"),
		_f("custom_form_sb5", "To Be Filled by Security", "Section Break", "custom_accountant_date"),
		_f("custom_security_name", "Name of Security In-charge", "Data", "custom_form_sb5"),
		_f("custom_security_signature", "Security Signature", "Signature", "custom_security_name"),
		_f("custom_form_cb5", None, "Column Break", "custom_security_signature"),
		_f("custom_security_date", "Date", "Date", "custom_form_cb5"),
		_f("custom_cows_count", "Number of Cows", "Int", "custom_security_date"),
	]
	# The accountant and security fill their blocks after the CEO signed and the
	# note was submitted, so those fields (from the accountant's section on) may
	# be changed on a submitted document.
	late = False
	for r in rows:
		if r.get("label") is None:
			r.pop("label")
		if r["fieldname"] == "custom_form_sb4":
			late = True
		if late and r["fieldtype"] not in ("Section Break", "Column Break"):
			r["allow_on_submit"] = 1
	return rows


# ---------------------------------------------------------------------------
# what we know about the animal
# ---------------------------------------------------------------------------


def _herd_yield(herd, days):
	"""Average net kg per cow per day over the last `days` recorded days, or None.

	Milk Recording is per herd per milking, not per animal, so this is the
	herd's average per cow and says so wherever it is shown. The larger milking
	of each day over the cows milked, as milk_by_herd does it.
	"""
	if not herd:
		return None
	rows = frappe.get_all(
		"Milk Recording",
		filters={"docstatus": 1, "herd": herd, "recording_date": [">=", add_days(today(), -days)]},
		fields=["recording_date", "net_yield_kg", "cows_milked"], limit_page_length=0,
	)
	per_day = {}
	for r in rows:
		d = per_day.setdefault(str(r.recording_date), {"kg": 0.0, "cows": 0})
		d["kg"] += flt(r.net_yield_kg)
		d["cows"] = max(d["cows"], int(r.cows_milked or 0))
	shares = [d["kg"] / d["cows"] for d in per_day.values() if d["cows"]]
	return flt(sum(shares) / len(shares), 2) if shares else None


def _milk_price():
	for field in ("custom_milk_price_per_kg", "custom_default_milk_price"):
		try:
			v = flt(frappe.db.get_single_value("Livestock Settings", field))
		except Exception:
			v = 0
		if v:
			return v
	return 0.0


def _feed_cost_per_day(herd, days=30):
	"""Her herd's feed cost per head per day over the recorded days of the last `days`."""
	if not herd:
		return None
	try:
		from upande_livestock.serverscripts.animals.bull_economics import _Cache

		costs = _Cache().herd_costs(herd)
	except Exception:
		return None
	cutoff = str(add_days(today(), -days))
	recent = [c for d, c in costs.items() if str(d) >= cutoff]
	return flt(sum(recent) / len(recent), 2) if recent else None


def _from_animal_finances(animal):
	"""The animal finances figures (animals/animal_finances, last 30 days), in this module's shape.

	Called without that endpoint's Stock Entry guard on purpose: the CEO reads the
	totals of a case he is deciding, not the stores' lines. None when it cannot be
	computed, and `finance` falls back to the simple herd-average version below.
	"""
	try:
		from upande_livestock.serverscripts.animals import animal_finances as af
		from upande_livestock.serverscripts.milking.milk_by_herd import window

		start, end = window(None, None)
		out = af.build(af.gather(animal, start, end), start, end)
	except Exception:
		return None
	t = out["totals"]
	days = max(out.get("days") or 1, 1)
	breakdown = [{"label": _("Milk income"), "value": t["income_per_day"], "unit": "per day"}]
	if out.get("earns_milk_income"):
		breakdown.append({"label": _("Milk, her share"), "value": round(t["milk_kg"] / days, 2), "unit": "kg/day"})
	for row in out.get("by_category", [])[:6]:
		breakdown.append({"label": f"{row['category']} ({row['kind']})", "value": round(row["amount"] / days, 2),
		                  "unit": "per day"})
	return {
		"herd": out.get("herd"), "cost_per_day": t["cost_per_day"], "output_per_day": t["income_per_day"],
		"net_per_day": round(t["income_per_day"] - t["cost_per_day"], 2),
		"milk_kg_30": round(t["milk_kg"] / days, 2) if out.get("earns_milk_income") else None,
		"milk_kg_7": _herd_yield(out.get("herd"), 7),
		"milk_price": None, "breakdown": breakdown,
		"basis": _("Animal finances over the last {0} days (herd shares, derived where not recorded).").format(days),
	}


def finance(animal):
	"""Daily cost against daily output, and what the output is made of.

	A SIMPLE VERSION, stated as one: the farm feeds and milks a herd, never an
	animal, so both sides are the herd's per-head figures over the last 30 days
	(feed cost per head per day from the feed actuals, kg of milk per cow per
	day from the milk recordings, valued at the Livestock Settings milk price).
	No other cost (labour, drugs, depreciation) is allocated here. When the
	animal finances endpoint exists it should replace this body; the shape
	(`cost_per_day`, `output_per_day`, `breakdown`) is what callers read.
	"""
	derived = _from_animal_finances(animal)
	if derived:
		return derived
	herd = frappe.db.get_value("Animal", animal, "current_herd")
	kg_30 = _herd_yield(herd, 30)
	kg_7 = _herd_yield(herd, 7)
	price = _milk_price()
	feed = _feed_cost_per_day(herd)
	output = flt(kg_30 * price, 2) if (kg_30 is not None and price) else None
	breakdown = []
	if kg_30 is not None:
		breakdown.append({"label": _("Milk, herd average per cow (30 days)"), "value": kg_30, "unit": "kg/day"})
	if kg_7 is not None:
		breakdown.append({"label": _("Milk, herd average per cow (7 days)"), "value": kg_7, "unit": "kg/day"})
	if price:
		breakdown.append({"label": _("Milk price"), "value": price, "unit": "per kg"})
	if feed is not None:
		breakdown.append({"label": _("Feed, herd cost per head"), "value": feed, "unit": "per day"})
	return {
		"herd": herd, "cost_per_day": feed, "output_per_day": output,
		"net_per_day": flt(output - feed, 2) if (output is not None and feed is not None) else None,
		"milk_kg_30": kg_30, "milk_kg_7": kg_7, "milk_price": price or None,
		"breakdown": breakdown,
		"basis": _("Herd averages over the last 30 days, not metered per animal."),
	}


def _health(animal):
	cases = frappe.get_all(
		"Livestock Health Case",
		filters={"animal": animal, "docstatus": ["<", 2], "case_status": ["in", ["Open", "Under Treatment", "Chronic"]]},
		fields=["name", "case_status", "confirmed_diagnosis", "provisional_diagnosis", "severity"],
		order_by="creation desc", limit_page_length=5,
	)
	if not cases:
		return _("Okay")
	return "; ".join(
		", ".join(x for x in (c.confirmed_diagnosis or c.provisional_diagnosis, c.case_status, c.severity) if x)
		for c in cases
	)


def _acquisition_cost(a):
	cost = flt(a.get("purchase_value"))
	if not cost and a.get("asset_link"):
		asset = frappe.db.get_value("Asset", a["asset_link"], ["net_purchase_amount", "purchase_amount"], as_dict=True)
		cost = flt(asset and (asset.net_purchase_amount or asset.purchase_amount))
	return cost


def key_stats(animal):
	"""The animal's key stats, as the CEO reads them and the form prints them."""
	a = frappe.db.get_value(
		"Animal", animal,
		["name", "burn_name", "book_number", "tag_number", "sex", "breed", "current_herd", "date_of_birth",
		 "acquisition_date", "origin", "repro_status", "parity", "last_calving_date", "status", "image",
		 "purchase_value", "asset_link", "last_weight_kg"],
		as_dict=True,
	)
	if not a:
		frappe.throw(_("{0} is not an animal on this farm.").format(animal))
	age_days = date_diff(today(), a.date_of_birth) if a.date_of_birth else None
	dim = date_diff(today(), a.last_calving_date) if a.last_calving_date else None
	fin = finance(animal)
	kg30 = fin["milk_kg_30"]
	parity = int(a.parity or 0)
	lact_status = _("Lactation {0}").format(parity) if parity else _("No calving yet")
	if a.repro_status:
		lact_status += f" · {a.repro_status}"
	if dim is not None and a.repro_status != "Dry":
		lact_status += _(" · {0} days in milk").format(dim)
	return {
		"animal": a.name,
		"name": a.burn_name or a.name,
		"burn_number": a.book_number or a.burn_name or a.name,
		"ear_tag": a.tag_number or a.name,
		"photo": a.image,
		"herd": a.current_herd,
		"breed": a.breed,
		"sex": a.sex,
		"date_of_birth": str(a.date_of_birth) if a.date_of_birth else None,
		"age_years": round(age_days / 365.25, 1) if age_days is not None else None,
		"joined_herd_on": str(a.acquisition_date or a.date_of_birth or "") or None,
		"acquisition_cost": _acquisition_cost(a),
		"lactation_number": parity,
		"lactation_status": lact_status,
		"days_in_milk": dim,
		"repro_status": a.repro_status,
		"last_weight_kg": flt(a.last_weight_kg) or None,
		"lactation_avg_yield": f"{kg30} kg/day (herd avg)" if kg30 is not None else "N/A",
		"weekly_avg_yield": f"{fin['milk_kg_7']} kg/day (herd avg)" if fin["milk_kg_7"] is not None else "N/A",
		"health": _health(a.name),
		"finance": fin,
	}


# ---------------------------------------------------------------------------
# the Delivery Note
# ---------------------------------------------------------------------------


def user_name(user):
	return (frappe.db.get_value("User", user, "full_name") or user) if user else None


def invoice_state(invoice):
	"""(docstatus, status, grand_total, outstanding, paid) of the Sales Invoice.

	ERPNext's own words: a Sales Invoice is Paid when it is submitted and its
	outstanding amount is cleared by Payment Entries (or credit notes). Nothing
	is stored beside it, so the answer can never be stale.
	"""
	if not invoice or not frappe.db.exists("Sales Invoice", invoice):
		return {"invoice": invoice, "docstatus": None, "status": None, "grand_total": 0.0, "outstanding": 0.0,
		        "paid": False}
	si = frappe.db.get_value(
		"Sales Invoice", invoice, ["docstatus", "status", "grand_total", "outstanding_amount"], as_dict=True)
	paid = si.docstatus == 1 and flt(si.outstanding_amount) <= 0 and si.status != "Return"
	return {"invoice": invoice, "docstatus": si.docstatus, "status": si.status,
	        "grand_total": flt(si.grand_total), "outstanding": flt(si.outstanding_amount), "paid": bool(paid)}


def payments(invoice):
	"""The submitted Payment Entries against the invoice, as the accountant's block needs them."""
	rows = frappe.db.sql(
		"""SELECT pe.name, pe.posting_date, pe.mode_of_payment, pe.bank_account, pe.paid_to,
		          pe.reference_no, per.allocated_amount
		   FROM `tabPayment Entry Reference` per
		   JOIN `tabPayment Entry` pe ON pe.name = per.parent
		   WHERE per.reference_doctype = 'Sales Invoice' AND per.reference_name = %s AND pe.docstatus = 1
		   ORDER BY pe.posting_date, pe.creation""",
		(invoice,), as_dict=True,
	)
	return rows


def accountant_block(invoice):
	rows = payments(invoice)
	if not rows:
		return {}
	last = rows[-1]
	return {
		"custom_amount_paid": sum(flt(r.allocated_amount) for r in rows),
		"custom_receipt_number": ", ".join(r.reference_no or r.name for r in rows),
		"custom_payment_mode": ", ".join(sorted({r.mode_of_payment for r in rows if r.mode_of_payment})) or None,
		"custom_bank_deposited": last.bank_account or last.paid_to,
		"custom_accountant_date": last.posting_date,
	}


def form_values(disposal):
	"""Every fetched line of the form for this Livestock Disposal (a document)."""
	stats = key_stats(disposal.animal)
	state = invoice_state(disposal.get("sales_invoice"))
	buyer = (frappe.db.get_value("Customer", disposal.customer, "customer_name")
	         if disposal.customer else disposal.buyer_name)
	return {
		"custom_livestock_disposal": disposal.name,
		"custom_cow_name": stats["name"],
		"custom_burn_number": stats["burn_number"],
		"custom_ear_tag": stats["ear_tag"],
		"custom_joined_herd_on": stats["joined_herd_on"],
		"custom_acquisition_cost": stats["acquisition_cost"],
		"custom_lactation_avg_yield": stats["lactation_avg_yield"],
		"custom_lactation_status": stats["lactation_status"],
		"custom_weekly_avg_yield": stats["weekly_avg_yield"],
		"custom_health_status": stats["health"],
		"custom_deformities": _("None"),
		"custom_disposal_reason": disposal.reason_details or disposal.get("custom_evidence")
		or frappe.db.get_value("Animal", disposal.animal, "custom_cull_reason"),
		"custom_recommended_value": flt(disposal.book_value),
		"custom_bid_value": flt(disposal.sale_price),
		"custom_buyer_name": buyer,
		"custom_approved_value": state["grand_total"] or flt(disposal.sale_price),
		"custom_manager_name": user_name(disposal.get("custom_approved_by") or frappe.session.user),
		"custom_ceo_name": user_name(disposal.get("custom_ceo_approved_by")),
		"custom_cows_count": 1,
		**accountant_block(disposal.get("sales_invoice")),
	}


def fill(dn, disposal):
	"""Write the fetched lines onto a Delivery Note (not saved)."""
	for field, value in form_values(disposal).items():
		if value not in (None, ""):
			dn.set(field, value)
	return dn


def refresh_accountant(dn):
	"""Pull the payment details onto the form again (the accountant may pay after it was made)."""
	if not dn.get("custom_livestock_disposal"):
		return dn
	invoice = frappe.db.get_value("Livestock Disposal", dn.custom_livestock_disposal, "sales_invoice")
	for field, value in accountant_block(invoice).items():
		if value not in (None, ""):
			dn.set(field, value)
	return dn
