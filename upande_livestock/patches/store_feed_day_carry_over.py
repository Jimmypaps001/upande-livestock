"""Store "New day starts from the last recorded day" as ticked where nothing is stored.

The day sheet already treats an unset switch as on; without a stored value the
Settings page shows it unticked while the sheet carries over, which reads as a lie.
"""

import frappe


def execute():
	if not frappe.get_meta("Livestock Settings").has_field("feed_day_carry_over"):
		return
	stored = frappe.db.sql(
		"select 1 from tabSingles where doctype='Livestock Settings' and field='feed_day_carry_over'"
	)
	if not stored:
		frappe.db.set_single_value("Livestock Settings", "feed_day_carry_over", 1)
