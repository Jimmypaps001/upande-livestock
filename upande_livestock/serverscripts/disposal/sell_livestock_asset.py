"""Sell the Asset behind an animal, booking the gain or loss.

Guards Asset — same reasoning as scrapping, and this one takes a price."""

import frappe
from frappe import _
from frappe.utils import flt

KG = "Kg"


def _kg_uom():
	"""The kilogram UOM on this site (ERPNext ships it as "Kg")."""
	if frappe.db.exists("UOM", KG):
		return KG
	for name in ("Kilogram", "kg"):
		if frappe.db.exists("UOM", name):
			return name
	return frappe.get_doc({"doctype": "UOM", "uom_name": KG}).insert(ignore_permissions=True).name


def _sale_lines(animal_doc, asset, asset_name, amount, per_kg, weight, rate_per_kg,
                income_account, expense_account, cost_center, revenue_account=None):
	"""The Sales Invoice lines for one animal.

	ERPNext refuses a fixed-asset line selling more units than the Asset holds
	(one animal is one unit), so a capitalised animal sold per kg gets two
	lines: the kilograms, at the price per kg, on the sale item; and the Asset
	itself at nil, which is what disposes it and books its book value out.
	"""
	label = animal_doc.burn_name or animal_doc.name
	lines = []
	if per_kg:
		kg_item = _sale_item()
		uom = _kg_uom()
		stock_uom = _sell_in_kg(kg_item, uom)
		lines.append({
			"item_code": kg_item,
			"description": "Livestock sale: " + label,
			"stock_uom": stock_uom,
			"uom": uom,
			"conversion_factor": 1,
			"qty": weight,
			"rate": rate_per_kg,
			"price_list_rate": rate_per_kg,
			"discount_percentage": 0,
			"income_account": revenue_account or income_account,
			"expense_account": expense_account,
			"cost_center": cost_center,
		})
	if asset:
		lines.append({
			"item_code": asset.item_code or "herd",
			"item_name": asset.item_name or asset.asset_name or "herd",
			"description": "Livestock sale: " + (asset.asset_name or asset_name),
			"item_group": frappe.db.get_value("Item", asset.item_code, "item_group") if asset.item_code else None,
			"stock_uom": "Nos",
			"uom": "Nos",
			"conversion_factor": 1,
			"qty": 1,
			"rate": 0 if per_kg else amount,
			"price_list_rate": 0 if per_kg else amount,
			"discount_percentage": 0,
			"income_account": income_account,
			"expense_account": expense_account,
			"is_fixed_asset": 1,
			"asset": asset_name,
			"cost_center": cost_center,
		})
	return lines


def _has_history(item):
	"""True when re-denominating the item's unit would rewrite real records."""
	if frappe.db.get_value("Item", item, "is_stock_item"):
		return True
	if frappe.db.exists("Bin", {"item_code": item}) or frappe.db.exists("Stock Ledger Entry", {"item_code": item}):
		return True
	for child in ("Sales Invoice Item", "Delivery Note Item", "Purchase Invoice Item", "Purchase Receipt Item"):
		if frappe.db.exists(child, {"item_code": item, "docstatus": 1}):
			return True
	return False


def _sell_in_kg(item, uom):
	"""Make the sale item's stock UOM kilograms (idempotent) and return it.

	A kilogram quantity is fractional; ERPNext rejects fractions on a
	whole-number stock UOM such as Nos, so the item must count in kg itself.
	"""
	if frappe.db.get_value("UOM", uom, "must_be_whole_number"):
		frappe.db.set_value("UOM", uom, "must_be_whole_number", 0)
	if frappe.db.get_value("Item", item, "stock_uom") != uom:
		if _has_history(item):
			frappe.throw(_(
				"The Animal Sale Item {0} is a stock item or already has transactions in another unit, "
				"so it cannot be switched to kilograms. Set a non-stock Animal Sale Item counted in {1} "
				"in Livestock Settings."
			).format(item, uom))
		frappe.db.set_value("Item", item, "stock_uom", uom)
		frappe.get_doc("Item", item).clear_cache()
	if not frappe.db.exists("UOM Conversion Detail", {"parent": item, "uom": uom}):
		doc = frappe.get_doc("Item", item)
		doc.append("uoms", {"uom": uom, "conversion_factor": 1})
		doc.save(ignore_permissions=True)
	return uom


def _sale_item():
	"""The item a per-kg line is invoiced on: the Animal Sale Item setting."""
	item = frappe.db.get_single_value("Livestock Settings", "custom_animal_sale_item")
	if not item:
		frappe.throw(_("Set the Animal Sale Item in Livestock Settings to invoice a sale per kg."))
	return item



def make_asset_sales_invoice(asset, item_code, company):
	"""ERPNext's `make_sales_invoice` for one head. Its arguments differ by release
	(`sell_qty` was added in 16.x), so quantity is passed only if it is accepted."""
	from erpnext.assets.doctype.asset.asset import make_sales_invoice

	try:
		return make_sales_invoice(asset=asset, item_code=item_code, company=company, sell_qty=1)
	except TypeError:
		return make_sales_invoice(asset=asset, item_code=item_code, company=company)

def build_sale_invoice(animal_name, customer, selling_amount, posting_date, farm=None, business_unit=None, terms=None):
	"""The draft Sales Invoice for selling this animal, built and not yet saved.

	`terms` is what the sale form settled (sale_invoice.resolve_terms); a caller with
	none (the loss flow, the REST endpoint) gets the same terms worked out from
	defaults, so every sale is complete the same way."""
	from upande_livestock.serverscripts.common import sale_invoice

	animal_doc = frappe.get_doc("Animal", animal_name)
	asset_name = animal_doc.asset_link
	asset = None
	if asset_name:
		asset = frappe.get_doc("Asset", asset_name)
		if asset.docstatus != 1:
			frappe.throw("Asset must be submitted before selling")
		if asset.status in ("Cancelled", "Sold", "Scrapped"):
			frappe.throw("Asset is already " + asset.status)

	if not terms:
		terms = sale_invoice.resolve_terms(
			animal_name, customer, selling_amount, posting_date, farm=farm, business_unit=business_unit
		)
	else:
		terms = dict(terms, customer=customer, amount=float(selling_amount), posting_date=str(posting_date))

	per_kg = terms.get("price_basis") == "Per kg" and flt(terms.get("weight_kg")) > 0 and flt(terms.get("rate")) > 0
	if not asset_name and not per_kg:
		# Kaitet: only a capitalised animal is sold per head, through its Asset.
		frappe.throw(
			"Animal " + str(animal_name) + " is not capitalised (no linked Asset); cannot sell as fixed asset."
		)
	sale_invoice.assert_ready(terms)

	if not asset_name:
		# Mutara: live cattle that were never capitalised are sold by the kilogram
		# on the Animal Sale Item — no Asset to dispose, so no fixed-asset line.
		si = _kg_sale_invoice(animal_doc, terms)
		return si, None, None, terms

	# ERPNext's own builder: it puts the asset on the invoice as a fixed-asset row,
	# takes the company's disposal account and the Asset's accounting dimensions.
	# Submitting the invoice is what sells the Asset (status Sold) and books the gain
	# or loss against the disposal account. sale_invoice.apply_terms then fills the
	# buyer, terms, receivable, cost centre, farm, business unit, taxes and eTIMS
	# codes, so Accounts receives a draft that needs nothing typed.
	si = make_asset_sales_invoice(asset_name, asset.item_code or "herd", terms["company"])
	sale_invoice.apply_terms(si, terms)
	return si, asset_name, asset, terms


def _kg_sale_invoice(animal_doc, terms):
	"""A draft Sales Invoice selling an uncapitalised animal by the kilogram."""
	from upande_livestock.serverscripts.common import sale_invoice

	company = terms["company"]
	income, expense, cost_center = frappe.get_cached_value(
		"Company", company, ["default_income_account", "default_expense_account", "cost_center"]
	)
	weight, rate = flt(terms["weight_kg"]), flt(terms["rate"])
	si = frappe.new_doc("Sales Invoice")
	si.customer = terms["customer"]
	si.company = company
	for line in _sale_lines(animal_doc, None, None, terms["amount"], True, weight, rate,
	                        income, expense, terms.get("cost_center") or cost_center):
		si.append("items", line)
	sale_invoice.apply_terms(si, terms)
	# apply_terms prices the first row as one head at the amount; this row is kilograms.
	row = si.items[0]
	row.qty = weight
	row.rate = rate
	row.price_list_rate = rate
	return si


def _sell_livestock_asset(
	animal=None,
	asset_name=None,
	customer=None,
	selling_amount=None,
	posting_date=None,
	farm=None,
	business_unit=None,
	terms=None,
	exit_weight_kg=None,
	price_per_kg=None,
):
	animal_name = animal or asset_name
	posting_date = posting_date or frappe.utils.today()

	if not animal_name:
		frappe.throw("animal is required")
	if not customer:
		frappe.throw("customer is required")
	if not terms and flt(price_per_kg) > 0:
		# Mutara's per-kg call folds into Kaitet's sale basis: the weight defaults to
		# the latest weighing and the amount follows from weight x rate.
		from upande_livestock.serverscripts.common import sale_invoice
		from upande_livestock.serverscripts.common.gain import latest_weight

		weight = flt(exit_weight_kg) or latest_weight(animal_name, posting_date)
		terms = sale_invoice.resolve_terms(
			animal_name, customer, None, posting_date, farm=farm, business_unit=business_unit,
			price_basis="Per kg", weight_kg=weight, rate=flt(price_per_kg),
		)
		selling_amount = selling_amount or terms["amount"]
	if not selling_amount:
		frappe.throw("selling_amount is required")

	selling_amount = float(selling_amount)
	si, asset_name, asset, terms = build_sale_invoice(
		animal_name, customer, selling_amount, posting_date, farm, business_unit, terms
	)

	si.flags.ignore_pricing_rule = True
	si.flags.ignore_permissions = True
	si.insert(ignore_permissions=True)

	from upande_livestock.serverscripts.disposal.notify_accounts import notify_sale_invoice

	notify_sale_invoice(animal_name, asset_name, customer, selling_amount, si.name, si.currency)

	# See scrap_livestock_asset: retirement belongs to api/animal.retire_animal(),
	# and this function does not commit.

	return {
		"success": True,
		"asset": asset_name,
		"sales_invoice": si.name,
		# A site without a Sales Invoice workflow (Mutara) has no workflow_state field.
		"workflow_state": si.get("workflow_state") or "Draft",
		"customer": customer,
		"selling_amount": selling_amount,
		"grand_total": si.grand_total,
		"currency": si.currency,
	}


@frappe.whitelist()
def sell_livestock_asset(animal=None, asset_name=None, customer=None, selling_amount=None, posting_date=None, farm=None, business_unit=None, exit_weight_kg=None, price_per_kg=None):
	"""REST entry point. The guard lives here, not in `_sell_livestock_asset`.

	`_sell_livestock_asset` is also called from
	`doctype/livestock_disposal/livestock_disposal.py` after the Disposal
	submits, inside a try/except that downgrades any failure to a toast. A guard
	in the shared function would therefore be swallowed: the animal would retire
	and the Journal Entry would silently never post. The desk path has already
	been permission-checked by the Disposal itself.

	Asset *write*, not create — this amends an existing Asset rather than making
	one. The Journal Entry and Sales Invoice it posts are inserted with
	ignore_permissions, so this is the only check standing.
	"""
	if not frappe.has_permission("Asset", "write"):
		frappe.throw(_("You are not permitted to sell a livestock Asset."), frappe.PermissionError)
	return _sell_livestock_asset(animal=animal, asset_name=asset_name, customer=customer, selling_amount=selling_amount, posting_date=posting_date, farm=farm, business_unit=business_unit, exit_weight_kg=exit_weight_kg, price_per_kg=price_per_kg)
