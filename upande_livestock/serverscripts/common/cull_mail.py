# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The two emails the CEO gets in a sale: the culling proposal, and the sign request."""

import frappe
from frappe import _
from frappe.utils import escape_html, fmt_money, get_url, get_url_to_form

from upande_livestock.serverscripts.common import culling, disposal_form


def approvals_url():
	return get_url("/livestock_app#/approvals")


def _row(stats, case):
	fin = stats["finance"]
	cells = (
		stats["name"], stats.get("herd") or "", f"{stats['age_years']} yrs" if stats["age_years"] is not None else "",
		stats["lactation_status"], stats["lactation_avg_yield"], stats.get("repro_status") or "",
		stats["health"],
		fmt_money(fin["cost_per_day"]) if fin["cost_per_day"] is not None else "n/a",
		fmt_money(fin["output_per_day"]) if fin["output_per_day"] is not None else "n/a",
		case.reason_details or case.get("custom_evidence") or "",
	)
	return "<tr>" + "".join(f"<td style='padding:4px 8px;border:1px solid #ddd'>{escape_html(str(c))}</td>" for c in cells) + "</tr>"


def proposal(cases):
	"""(subject, html) for the "Culling proposal" listing the proposed cows and their key stats."""
	head = (_("Cow"), _("Herd"), _("Age"), _("Lactation"), _("Yield"), _("Repro"), _("Health"),
	        _("Cost / day"), _("Output / day"), _("Reason"))
	rows = "".join(_row(disposal_form.key_stats(c.animal), c) for c in cases)
	th = "".join(f"<th style='padding:4px 8px;border:1px solid #ddd;text-align:left'>{h}</th>" for h in head)
	body = (
		"<p>" + _("{0} animal(s) are proposed for culling and wait for your approval.").format(len(cases)) + "</p>"
		f"<table style='border-collapse:collapse;font-size:12px'><tr>{th}</tr>{rows}</table>"
		f"<p><a href=\"{approvals_url()}\">" + _("Open the Approvals page") + "</a></p>"
	)
	return _("Culling proposal"), body


def signature_request(case):
	"""(subject, html): the filled invoice and sale amount, asking the CEO to sign the disposal form."""
	state = disposal_form.invoice_state(case.sales_invoice)
	body = (
		"<p>" + _("The sale of {0} is paid and its delivery note is ready. Please sign the disposal "
		          "approval form.").format(escape_html(case.animal_name or case.animal)) + "</p><ul>"
		f"<li>{_('Buyer')}: {escape_html(case.buyer_name or case.customer or '')}</li>"
		f"<li>{_('Sale amount')}: {escape_html(fmt_money(state['grand_total']))}</li>"
		f"<li>{_('Invoice')}: <a href=\"{get_url_to_form('Sales Invoice', case.sales_invoice)}\">{escape_html(case.sales_invoice)}</a> ({escape_html(state['status'] or '')})</li>"
		f"<li>{_('Delivery Note')}: <a href=\"{get_url_to_form('Delivery Note', case.custom_delivery_note)}\">{escape_html(case.custom_delivery_note)}</a></li></ul>"
		f"<p><a href=\"{approvals_url()}\">" + _("Open the Approvals page to sign the disposal form") + "</a></p>"
	)
	return _("Disposal form to sign: {0}").format(case.animal_name or case.animal), body


def claim_signature_request(case, claim=None):
	"""(subject, html): an insured animal's disposal record, asking the CEO to sign. No sale, no delivery note."""
	name = case.animal_name or case.animal
	lines = [f"<li>{_('Insurance claim')}: {escape_html(case.get('custom_insurance_claim') or '')}"
	         f" ({escape_html((claim or {}).get('status') or '')})</li>"]
	if claim:
		lines.append(f"<li>{_('Amount approved')}: {escape_html(fmt_money(claim.get('amount_approved') or 0))}</li>")
	body = (
		"<p>" + _("The insurer has decided the claim for {0}. Please sign the disposal record so she can leave the "
		          "farm.").format(escape_html(name)) + "</p><ul>" + "".join(lines) + "</ul>"
		f"<p><a href=\"{approvals_url()}\">" + _("Open the Approvals page to sign the disposal record") + "</a></p>"
	)
	return _("Disposal record to sign: {0}").format(name), body
