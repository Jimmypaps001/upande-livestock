# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import flt

from upande_livestock.serverscripts.common import backdate, colostrum
from upande_livestock.serverscripts.common import cost_center as livestock_cost_center


def _item_account(item_code, company, fieldname):
	"""Resolve an item's account the way Frappe 16 does: Item Defaults, then the
	Item Group's defaults. Returns None when neither level defines it.

	Kept as a module function rather than a method so api/operations.py and the
	drug/feed flows can reuse the same resolution order.
	"""
	if not (item_code and company):
		return None
	value = frappe.db.get_value(
		"Item Default",
		{"parent": item_code, "parenttype": "Item", "company": company},
		fieldname,
	)
	if value:
		return value
	item_group = frappe.db.get_value("Item", item_code, "item_group")
	if not item_group:
		return None
	return frappe.db.get_value(
		"Item Default",
		{"parent": item_group, "parenttype": "Item Group", "company": company},
		fieldname,
	)


class MilkRecording(Document):
	def validate(self):
		# The whole point of a milk record is the amount milked. Frappe's `reqd`
		# lets a numeric 0 through, so guard the actual value: no record may be
		# saved/submitted without a positive yield for the herd milked.
		if flt(self.total_yield_kg) <= 0:
			frappe.throw("Enter the amount of milk produced (Total Yield must be greater than 0).")
		# Compute the derived (read-only) figures server-side so every entry path
		# — desk form, the Operations block, or the API — is consistent and the
		# after-submit Stock Entry always has a correct net_yield_kg.
		self._settle_purpose()

		# Milk poured away is a loss, and a loss with no reason recorded cannot be
		# reduced. mandatory_depends_on covers the desk form; this covers the API
		# and the Operations block, which do not evaluate it.
		if flt(self.discarded_kg) > 0 and not self.get("discard_reason"):
			frappe.throw("Say why {0} kg was discarded — it is a loss, and an unexplained "
			             "loss cannot be acted on.".format(flt(self.discarded_kg)))
		if self.get("discard_reason") == "Other" and not self.get("discard_reason_notes"):
			frappe.throw("Describe the reason for the discard.")

		# custom_is_backdated is read_only on the form only; a REST client can set it
		# alongside a date that is not in the past and collect the guard exemption and
		# the stock suppression it buys. Clear a claim the date does not support —
		# the flag stays stored, never derived, so this only ever unsets a false one.
		backdate.assert_not_future(self.recording_date, "Recording Date")
		backdate.sanitise(self, "recording_date")
		self._assert_stores_belong_to_company()

	def _settle_purpose(self):
		"""What the milking is for decides where its milk goes.

		Normal: net = total less discarded, sold at the price. Antibiotic: the
		cows are under withdrawal, so ALL of it is withheld: received into the
		antibiotic store, tagged, never sold (counted as discarded on the
		dashboard). Colostrum: what is not discarded is received into the
		colostrum store for the calves. Neither is saleable, so net and revenue
		are 0 and every report that sums net yield leaves them out unprompted.

		Both say WHICH COWS gave it (`animals`), with a yield each when weighed.
		"""
		purpose = colostrum.purpose_of(self)
		self.milk_purpose = purpose
		rows, seen = [], set()
		for row in self.get("animals") or []:
			if row.animal and row.animal not in seen:
				seen.add(row.animal)
				rows.append(row)
		self.set("animals", rows)
		if purpose != colostrum.NORMAL and not rows:
			frappe.throw("Pick the cows that gave this {0} milk.".format(purpose.lower()))
		weighed = sum(flt(r.yield_kg) for r in rows)
		if rows and not flt(self.total_yield_kg) and weighed > 0:
			self.total_yield_kg = weighed
		if rows and (purpose != colostrum.NORMAL or not self.cows_milked):
			self.cows_milked = len(rows)
		total = flt(self.total_yield_kg)
		if purpose == colostrum.ANTIBIOTIC:
			self.discarded_kg = total
			self.discard_reason = "Antibiotic withdrawal"
		if flt(self.discarded_kg) > total:
			frappe.throw("Discarded milk cannot exceed the total yield.")
		kept = total - flt(self.discarded_kg)
		self.colostrum_kg = kept if purpose == colostrum.COLOSTRUM else 0
		self.net_yield_kg = kept if purpose == colostrum.NORMAL else 0
		if purpose != colostrum.NORMAL:
			self.price_per_kg = 0
		self.milk_revenue = flt(self.net_yield_kg) * flt(self.price_per_kg)
		if purpose != colostrum.NORMAL and not colostrum.store_for(purpose):
			colostrum.ensure_setup(self.company)
			if not colostrum.store_for(purpose):
				frappe.throw("The {0} milk warehouse is not set in Livestock Settings (Dairy tab).".format(purpose.lower()))

	def _milk_stores(self):
		"""(milk store, discard store) — the record's own, else Livestock Settings'."""
		target = self.target_warehouse or frappe.db.get_single_value(
			"Livestock Settings", "custom_milk_target_warehouse"
		)
		discard = frappe.db.get_single_value("Livestock Settings", "custom_milk_discard_warehouse")
		return target, discard

	def _assert_stores_belong_to_company(self):
		"""The milk posts under this record's company, into stores of that company.

		Posting used to take Livestock Settings' company and ignore this one, so
		milk entered under Kaitet Group was received as Karen Roses'. A store of
		another company now stops the save, where it can be put right, instead
		of posting the milk somewhere the record does not say.
		"""
		if not self.company:
			return
		stores = list(self._milk_stores())
		if colostrum.purpose_of(self) != colostrum.NORMAL:
			stores.append(colostrum.store_for(colostrum.purpose_of(self)))
		for store in stores:
			owner = store and frappe.db.get_value("Warehouse", store, "company")
			if owner and owner != self.company:
				frappe.throw(
					f"{store} belongs to {owner}, not {self.company}. Record the milking "
					f"under {owner}, or name a {self.company} milk store."
				)

	def on_cancel(self):
		"""Take back what on_submit posted.

		There was no on_cancel, so a cancelled recording left its milk in stock
		and its revenue booked. Neither posting links back here, so Frappe's own
		linked-document check never asked.
		"""
		for doctype, name in (("Journal Entry", self.journal_entry), ("Stock Entry", self.stock_entry)):
			if name and frappe.db.get_value(doctype, name, "docstatus") == 1:
				posting = frappe.get_doc(doctype, name)
				posting.flags.ignore_permissions = True
				posting.cancel()

	def on_submit(self):
		"""Post the milk into stock (+ a best-effort revenue Journal Entry) — unless
		this recording is backdated, in which case nothing posts. See
		`post_stock_and_revenue` for what "post" means and why a backdated one
		skips it.
		"""
		if self.get("custom_is_backdated"):
			return
		self.post_stock_and_revenue()

	def post_stock_and_revenue(self):
		"""Post the milk into stock (+ a best-effort revenue Journal Entry).

		Ported from the "Milk Recording After Submit - Stock Entry" Server Script.
		Item / warehouses / stock-entry-type / accounts all come from Livestock
		Settings or this record — no hardcoded company or warehouse.

		Runs on `self.recording_date` / `self.milking_time`, never today's — which
		is what lets it double as the replay path. `on_submit` calls this directly
		for a live (non-backdated) recording; `serverscripts/milking/replay_deferred_milk.py`
		calls it later, on the same document, for one that was backdated at submit
		time and so skipped this the first time round.

		A BACKDATED RECORDING POSTS NOTHING AT SUBMIT TIME. Loading three months of
		milk notebooks under a banner that reads "You are not affecting stocks" used
		to add three months of production to *today's* milk balance, because nothing
		asked whether the record was historical — and the two postings did not even
		agree with each other about the day, since the Stock Entry set `posting_date`
		without `set_posting_time`, which ERPNext then overwrote with now, while the
		Journal Entry kept `recording_date`. The yield, the discard and the revenue
		are all still recorded on the document; a later reconciliation finds the
		work left to do with

		    custom_is_backdated = 1 AND stock_entry IS NULL

		Milk Recording carries no dedicated "unposted" flag of its own (Livestock
		Event's `custom_unposted_drugs` has no twin here), and inventing one is
		schema this fix pass is not authorised to add — the pair above identifies
		the same set exactly, because the only route that fills `stock_entry` is
		this one, whether it runs from `on_submit` or from the replay endpoint.
		"""
		company = self.company or frappe.db.get_single_value("Livestock Settings", "custom_default_company")
		milk_item = frappe.db.get_single_value("Livestock Settings", "custom_milk_item")
		target_wh, discard_wh = self._milk_stores()
		se_type = (
			frappe.db.get_single_value("Livestock Settings", "custom_milking_stock_entry_type") or "Milking"
		)
		# Frappe 16 resolves an item's accounts from its Item Defaults, falling back to
		# its Item Group's — so when the record does not name an income account, look
		# it up the same way rather than silently skipping the revenue JE (which is
		# what happened before: income_account is not a required field and nothing
		# ever populated it).
		income_acct = self.income_account or _item_account(milk_item, company, "income_account")
		credit_acct = frappe.db.get_single_value("Livestock Settings", "custom_default_credit_account")
		cost_center = self.cost_center
		net_yield = flt(self.net_yield_kg)
		discarded = flt(self.discarded_kg)
		revenue = flt(self.milk_revenue)

		purpose = colostrum.purpose_of(self)
		if not milk_item:
			frappe.throw("Milk item not set in Livestock Settings (custom_milk_item).")
		if purpose == colostrum.NORMAL and not target_wh:
			frappe.throw("Milk target warehouse not set in Livestock Settings or on this record.")

		# 1. Stock Entry (type Milking) — carries the milking time + cows milked.
		# The recording's own clock time is the posting time, so two milkings on the
		# same day land in the right stock order instead of both at midnight.
		se = frappe.new_doc("Stock Entry")
		se.stock_entry_type = colostrum.ensure_entry_type(colostrum.ENTRY_TYPES[purpose]) if purpose != colostrum.NORMAL else se_type
		se.custom_milk_tag = colostrum.TAGS[purpose]
		se.custom_milk_recording = self.name
		se.company = company
		# Without set_posting_time ERPNext replaces both of the next two lines with
		# "now" on insert, so the comment above was describing an intention the code
		# did not carry out: two milkings on one day both landed at the submit time,
		# and a recording entered a day late landed on the wrong day entirely.
		se.set_posting_time = 1
		se.posting_date = self.recording_date
		se.posting_time = self.milking_time or "00:00:00"
		se.custom_milking_time = self.milking_time
		se.custom_cows_milked = self.cows_milked
		se.remarks = "Milk Recording - {0} - {1} - {2}".format(
			self.herd, self.milking_time, self.recording_date
		)

		# A Material Receipt of milk needs a valuation, and milk has no purchase price
		# — it is produced by the herd. The Item's own valuation_rate is the standard
		# cost to use; when a site has not set one, the row is flagged
		# allow_zero_valuation_rate so the receipt still posts. Without either, ERPNext
		# throws "Valuation Rate for the Item ... is required" and the whole Stock
		# Entry is lost.
		valuation = flt(frappe.db.get_value("Item", milk_item, "valuation_rate"))

		def _milk_row(qty, warehouse, item_code=milk_item, rate=None):
			rate = valuation if rate is None else rate
			row = se.append("items", {})
			row.item_code = item_code
			row.qty = qty
			row.t_warehouse = warehouse
			if rate > 0:
				row.basic_rate = rate
			else:
				row.allow_zero_valuation_rate = 1
			if cost_center:
				row.cost_center = cost_center
			return row

		if net_yield > 0 and purpose == colostrum.NORMAL:
			_milk_row(net_yield, target_wh)

		# Antibiotic and colostrum milk is the same milk item, received into its
		# own tagged store so it cannot reach the saleable tank. Antibiotic milk is
		# held whole (it is also counted as discarded on the record).
		if purpose == colostrum.COLOSTRUM and flt(self.colostrum_kg) > 0:
			_milk_row(flt(self.colostrum_kg), colostrum.store_for(purpose))
		if purpose == colostrum.ANTIBIOTIC and discarded > 0:
			_milk_row(discarded, colostrum.store_for(purpose))

		if discarded > 0 and discard_wh and purpose != colostrum.ANTIBIOTIC:
			_milk_row(discarded, discard_wh)

		# The recording's own cost centre wins where it has one; `stamp` only
		# fills rows left blank. Without this the milk rows carried none at all
		# whenever the record did not name one, and ERPNext refused the receipt
		# — four `Milk Recording Stock Entry creation failed` errors on
		# 2026-09-22 died exactly there. See common/cost_center for the chain.
		if not se.items:
			# An antibiotic milking with no discard store has nothing to receive:
			# it is recorded and counted as discarded, and no stock moves.
			return

		livestock_cost_center.stamp(se, company, herd=self.herd)

		try:
			se.insert(ignore_permissions=True)
			se.submit()
			frappe.db.set_value("Milk Recording", self.name, "stock_entry", se.name)
		except Exception as e:
			# Previously this only wrote to the Error Log, so the user was told
			# "Stock Entry created" while no stock had moved at all. Tell them.
			frappe.log_error(
				message=frappe.get_traceback(), title="Milk Recording Stock Entry creation failed"
			)
			frappe.msgprint(
				"The milk was recorded but no stock was posted: {0}".format(str(e)),
				alert=True,
				indicator="red",
				title="Stock Entry failed",
			)

		# 2. Revenue JE (best-effort — skipped unless an income account is configured)
		# The credit account is one site-wide setting, and the record's company
		# need not own it: live's is a Westwood account while its milk is entered
		# under Kaitet Group too. Said plainly and skipped, rather than left to
		# fail inside ERPNext and surface as its message.
		foreign = [
			acct for acct in (income_acct, credit_acct)
			if acct and frappe.db.get_value("Account", acct, "company") != company
		]
		if revenue > 0 and foreign:
			frappe.msgprint(
				f"The milk was posted but its revenue was not: {', '.join(foreign)} "
				f"does not belong to {company}. Set accounts of {company} in Livestock Settings.",
				alert=True,
				indicator="orange",
			)
		elif revenue > 0 and income_acct and credit_acct:
			try:
				je = frappe.new_doc("Journal Entry")
				je.company = company
				je.posting_date = self.recording_date
				je.user_remark = "Milk sales - {0} - {1} - {2} kg".format(
					self.herd, self.milking_time, net_yield
				)
				cr = je.append("accounts", {})
				cr.account = income_acct
				cr.credit_in_account_currency = revenue
				# Same chain as the Stock Entry above: the herd that produced
				# the milk is charged for it, not the company default.
				je_cost_center = cost_center or livestock_cost_center.resolve(company, herd=self.herd)
				if je_cost_center:
					cr.cost_center = je_cost_center
				dr = je.append("accounts", {})
				dr.account = credit_acct
				dr.debit_in_account_currency = revenue
				je.insert(ignore_permissions=True)
				je.submit()
				frappe.db.set_value("Milk Recording", self.name, "journal_entry", je.name)
			except Exception as e:
				frappe.log_error(message=frappe.get_traceback(), title="Milk Recording revenue JE failed")
				frappe.msgprint(
					"The milk was recorded but the revenue Journal Entry did not post: {0}".format(str(e)),
					alert=True,
					indicator="orange",
					title="Revenue JE failed",
				)

		se_ref = frappe.db.get_value("Milk Recording", self.name, "stock_entry")
		if not se_ref:
			# Do not claim a Stock Entry that does not exist; the failure above already
			# said what went wrong.
			return
		frappe.msgprint(
			"Stock Entry "
			+ se_ref
			+ " created. "
			+ str(flt(self.colostrum_kg) if purpose == colostrum.COLOSTRUM else net_yield)
			+ (" kg colostrum posted." if purpose == colostrum.COLOSTRUM else " kg milk posted.")
			+ (" Revenue KES " + str(int(revenue)) + "." if revenue > 0 else ""),
			indicator="green",
			title="Milk Recording submitted",
		)
