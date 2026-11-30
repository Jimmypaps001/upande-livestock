# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class Animal(Document):
	def validate(self):
		self._book_number_is_unique()

	def _book_number_is_unique(self):
		"""No two animals share a book number.

		Checked when the animal is new or its book number changed, so an older
		record that already shares one (see the duplicate report) can still be
		saved for other reasons while it waits to be corrected.
		"""
		number = (self.get("book_number") or "").strip()
		if not number:
			return
		if not self.is_new():
			before = self.get_doc_before_save()
			if before and (before.get("book_number") or "").strip() == number:
				return
		from upande_livestock.serverscripts.common import animal_id

		held = animal_id.holder(number, exclude=self.name)
		if held:
			frappe.throw(_("Book number {0} already belongs to {1} ({2}).").format(
				number, held[1], held[0]))

	def on_update(self):
		# Recompute Herd headcount when an Animal is created/updated.
		# (Movement events are handled in LivestockEvent; this covers direct edits.)
		# Ported from the "Number of animals in a Herd" Server Script.
		self._recount(self.get("current_herd"))

		# An edit that moves the animal between herds leaves the OLD herd one
		# too many. get_doc_before_save() is the only place the previous value
		# still exists by the time this runs.
		before = self.get_doc_before_save()
		if before and before.get("current_herd") and before.current_herd != self.get("current_herd"):
			self._recount(before.current_herd)

	def after_delete(self):
		# Nothing recomputed on delete, so a deleted animal stayed in its herd's
		# headcount for good — and the feeding programme went on manufacturing a
		# ration for it. Runs after the row is gone so the count is the new one.
		self._recount(self.get("current_herd"))

	@staticmethod
	def _recount(herd):
		if not herd:
			return
		# One definition of "in this herd", in api.animal — a second copy here
		# is how the count and the disposal path drifted apart before.
		from upande_livestock.serverscripts.common.animal import recompute_herd_count

		recompute_herd_count(herd)
