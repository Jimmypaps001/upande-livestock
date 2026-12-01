# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The emails the CEO gets in a cull: the proposal, the sale value, and the form to sign.

Each one names the animal (name and tag), why she is leaving, who asked and
when, the money where there is any, and ends with one button to the desk
Approvals page, where the CEO acts. Subjects carry the animal, so an inbox
reads as a list of decisions without opening anything.
"""

import frappe
from frappe import _
from frappe.utils import escape_html, fmt_money, format_datetime, get_fullname, get_url, now_datetime

from upande_livestock.serverscripts.common import culling, disposal_form

CELL = "padding:6px 10px;border:1px solid #e3e3e3;vertical-align:top"
HEAD = CELL + ";background:#f6f6f4;text-align:left;font-weight:600"


def approvals_url():
	"""The desk app's Approvals page on this site (the site's own host, never a hard-coded one)."""
	return get_url("/livestock_app#/approvals")


def _e(value) -> str:
	return escape_html(str(value if value is not None else ""))


def _button(label: str) -> str:
	return (
		f"<p style='margin:20px 0'><a href=\"{approvals_url()}\" style='display:inline-block;padding:10px 18px;"
		"background:#1f5130;color:#ffffff;text-decoration:none;border-radius:6px;font-weight:600'>"
		f"{_e(label)}</a></p>"
		f"<p style='font-size:12px;color:#777'>{_('Or open this link')}: "
		f"<a href=\"{approvals_url()}\">{_e(approvals_url())}</a></p>"
	)


def _wrap(intro: str, content: str, button: str) -> str:
	return (
		"<div style='font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222;line-height:1.45'>"
		f"<p>{intro}</p>{content}{_button(button)}</div>"
	)


def _tag(stats) -> str:
	"""'tag 1234 · book 56/21', leaving out what equals the name."""
	bits = []
	if stats.get("ear_tag") and stats["ear_tag"] != stats.get("name"):
		bits.append(_("tag {0}").format(stats["ear_tag"]))
	if stats.get("burn_number") and stats["burn_number"] not in (stats.get("name"), stats.get("ear_tag")):
		bits.append(_("book {0}").format(stats["burn_number"]))
	return " · ".join(bits)


def _who(case) -> tuple[str, str]:
	user = case.get("custom_sent_by") or frappe.session.user
	when = case.get("custom_sent_on") or now_datetime()
	return get_fullname(user), format_datetime(when, "dd MMM yyyy HH:mm")


def _reason(case) -> str:
	return case.reason_details or case.get("custom_evidence") or _("No reason written")


def _flow_label(case) -> str:
	return _("Insurance disposal") if case.custom_cull_flow == culling.CLAIM else _("Sale")


def _money(value) -> str:
	return fmt_money(value) if value is not None else "n/a"


def _row(stats, case):
	fin = stats["finance"]
	tag = _tag(stats)
	animal = f"<b>{_e(stats['name'])}</b>" + (f"<br><span style='color:#666'>{_e(tag)}</span>" if tag else "")
	cells = (
		animal,
		_e(_flow_label(case)) + (f"<br><span style='color:#666'>{_('insured')} {_e(fmt_money(case.get('custom_sum_insured')))}</span>"
		                        if case.custom_cull_flow == culling.CLAIM and case.get("custom_sum_insured") else ""),
		_e(stats.get("herd") or ""),
		_e(f"{stats['age_years']} yrs" if stats["age_years"] is not None else ""),
		_e(stats["lactation_status"]) + f"<br><span style='color:#666'>{_e(stats['lactation_avg_yield'])}</span>",
		_e(stats["health"]),
		_e(_money(fin["cost_per_day"])) + " / " + _e(_money(fin["output_per_day"])),
		_e(_reason(case)),
	)
	return "<tr>" + "".join(f"<td style='{CELL}'>{c}</td>" for c in cells) + "</tr>"


def proposal(cases):
	"""(subject, html) for the "Culling proposal" listing the proposed animals and their key stats."""
	stats = [disposal_form.key_stats(c.animal) for c in cases]
	if len(cases) == 1:
		tag = _tag(stats[0])
		subject = _("Culling proposal: {0}").format(stats[0]["name"] + (f" ({tag})" if tag else ""))
	else:
		subject = _("Culling proposal: {0} animals").format(len(cases))
	who, when = _who(cases[0])
	head = (_("Animal"), _("Route"), _("Herd"), _("Age"), _("Lactation / yield"), _("Health"),
	        _("Cost / output per day"), _("Reason"))
	th = "".join(f"<th style='{HEAD}'>{h}</th>" for h in head)
	rows = "".join(_row(s, c) for s, c in zip(stats, cases))
	intro = _("{0} proposed {1} for culling on {2}. Nothing happens until you approve.").format(
		f"<b>{_e(who)}</b>",
		_("this animal") if len(cases) == 1 else _("{0} animals").format(len(cases)), _e(when))
	table = f"<table style='border-collapse:collapse;font-size:13px'><tr>{th}</tr>{rows}</table>"
	return subject, _wrap(intro, table, _("Approve or reject on the Approvals page"))


def _facts(items) -> str:
	return ("<table style='border-collapse:collapse;font-size:13px'>"
	        + "".join(f"<tr><th style='{HEAD}'>{_e(k)}</th><td style='{CELL}'>{v}</td></tr>" for k, v in items if v)
	        + "</table>")


def _animal_facts(case, stats):
	tag = _tag(stats)
	return [
		(_("Animal"), f"<b>{_e(stats['name'])}</b>" + (f" ({_e(tag)})" if tag else "")),
		(_("Herd"), _e(stats.get("herd") or "")),
		(_("Reason"), _e(_reason(case))),
	]


def value_request(case):
	"""(subject, html): buyer and price agreed, the draft invoice waits for the CEO to approve its value."""
	stats = disposal_form.key_stats(case.animal)
	state = disposal_form.invoice_state(case.sales_invoice)
	who = get_fullname(case.get("custom_approved_by") or frappe.session.user)
	facts = _animal_facts(case, stats) + [
		(_("Buyer"), _e(case.buyer_name or case.customer or "")),
		(_("Sale value"), f"<b>{_e(fmt_money(state['grand_total']))}</b>"),
		(_("Draft invoice"), _e(case.sales_invoice or "")),
		(_("Agreed by"), _e(who)),
	]
	intro = _("The buyer and price for {0} are agreed. The invoice cannot be finalised until you approve "
	          "the sale value.").format(f"<b>{_e(stats['name'])}</b>")
	subject = _("Sale value to approve: {0} — {1}").format(stats["name"], fmt_money(state["grand_total"]))
	return subject, _wrap(intro, _facts(facts), _("Approve the sale value"))


def signature_request(case):
	"""(subject, html): the filled invoice and sale amount, asking the CEO to sign the disposal form."""
	stats = disposal_form.key_stats(case.animal)
	state = disposal_form.invoice_state(case.sales_invoice)
	facts = _animal_facts(case, stats) + [
		(_("Buyer"), _e(case.buyer_name or case.customer or "")),
		(_("Sale amount"), f"<b>{_e(fmt_money(state['grand_total']))}</b>"),
		(_("Invoice"), _e(f"{case.sales_invoice} ({state['status'] or ''})")),
		(_("Delivery note"), _e(case.get("custom_delivery_note") or "")),
	]
	intro = _("The sale of {0} is paid and its delivery note is ready. Please sign the disposal approval "
	          "form.").format(f"<b>{_e(stats['name'])}</b>")
	return (_("Disposal form to sign: {0}").format(stats["name"]),
	        _wrap(intro, _facts(facts), _("Sign the disposal form")))


def claim_signature_request(case, claim=None):
	"""(subject, html): an insured animal's disposal record, asking the CEO to sign. No sale, no delivery note."""
	name = case.animal_name or case.animal
	facts = [
		(_("Animal"), f"<b>{_e(name)}</b>"),
		(_("Reason"), _e(_reason(case))),
		(_("Insurance claim"), _e(f"{case.get('custom_insurance_claim') or ''} ({(claim or {}).get('status') or ''})")),
	]
	if claim:
		facts.append((_("Amount approved"), f"<b>{_e(fmt_money(claim.get('amount_approved') or 0))}</b>"))
	intro = _("The insurer has decided the claim for {0}. Please sign the disposal record so she can leave the "
	          "farm.").format(f"<b>{_e(name)}</b>")
	return _("Disposal record to sign: {0}").format(name), _wrap(intro, _facts(facts), _("Sign the disposal record"))
