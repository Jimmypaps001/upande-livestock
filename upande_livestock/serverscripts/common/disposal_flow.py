# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The ERPNext side of a livestock sale: the invoice, the payment check, the Delivery Note.

ERPNext defaults used, and where we extend them:

* Sales Invoice: ERPNext's `make_sales_invoice` for the Asset (via
  disposal/sell_livestock_asset.build_sale_invoice). Created as a DRAFT when the
  manager agrees the buyer; Accounts submits it (submitting is what sells the
  Asset). EXTENSION: submit is blocked until the CEO approved the sale value
  (`invoice_before_submit`).
* Paid: ERPNext's own Payment Entry against the Sales Invoice; the invoice
  becomes "Paid" when its outstanding amount is cleared. Nothing is stored
  beside it (`disposal_form.invoice_state`). M-Pesa buyers: no special rule, a
  Payment Entry in any mode (M-Pesa included, or no mode) settles it.
* Delivery Note: ERPNext's native `make_delivery_note` mapper on the submitted
  invoice. EXTENSION: carries the Disposal Approval Form fields, and cannot be
  made or submitted before the invoice is paid (`delivery_note_before_submit`).
"""

import frappe
from frappe import _

from upande_livestock.serverscripts.common import culling, disposal_form


def invoice_before_submit(doc, method=None):
	culling.assert_invoice_may_submit(doc.name)


def delivery_note_before_submit(doc, method=None):
	"""Nothing is delivered before it is paid."""
	disposal = doc.get("custom_livestock_disposal")
	if not disposal:
		return
	invoice = frappe.db.get_value("Livestock Disposal", disposal, "sales_invoice")
	if not disposal_form.invoice_state(invoice)["paid"]:
		frappe.throw(_("Invoice {0} is not paid yet. The animal is not delivered before it is.").format(invoice or ""),
		             title=_("Not paid"))


def create_draft_invoice(disposal, terms):
	"""The draft Sales Invoice for the sale the manager agreed; returns it, saved."""
	from upande_livestock.serverscripts.common import loss
	from upande_livestock.serverscripts.disposal.sell_livestock_asset import build_sale_invoice

	held = loss.sale_gate_message(disposal.animal, exclude_case=disposal.name)
	if held:
		frappe.throw(held, title=_("Waiting for the insurance claim"))
	si, _asset_name, _asset, _terms = build_sale_invoice(
		disposal.animal, terms["customer"], terms["amount"], terms["posting_date"], terms=terms)
	si.flags.ignore_pricing_rule = True
	si.insert(ignore_permissions=True)
	return si


def make_delivery_note(disposal):
	"""ERPNext's Sales Invoice -> Delivery Note mapper, carrying the form (saved as a draft)."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_delivery_note as mapper

	state = disposal_form.invoice_state(disposal.sales_invoice)
	if state["docstatus"] != 1:
		frappe.throw(_("Invoice {0} has not been submitted by Accounts yet.").format(disposal.sales_invoice))
	if not state["paid"]:
		frappe.throw(_("Invoice {0} is not paid ({1} outstanding). A Delivery Note is made once it is paid.")
		             .format(disposal.sales_invoice, state["outstanding"]))
	dn = mapper(disposal.sales_invoice)
	if dn.get("letter_head") and not frappe.db.exists("Letter Head", dn.letter_head):
		dn.letter_head = None  # the invoice's company names a letter head that is gone
	disposal_form.fill(dn, disposal)
	# A site may make its own fields mandatory on every Delivery Note (vehicle, departing
	# time...). This note is the disposal form; the gate staff fill those where they apply.
	dn.flags.ignore_mandatory = True
	dn.flags.ignore_permissions = True
	dn.insert(ignore_permissions=True)
	return dn
