"""Switch the day sheet's carry-over (Livestock Settings > feed_day_carry_over) for one test.

Written straight to tabSingles, which is what `feed_actuals.carry_over_on` reads, so it
works on a site that has not migrated the field yet; the previous value is put back."""

import frappe

from upande_livestock.serverscripts.common.timings import read_setting

FIELD = "feed_day_carry_over"


def _write(value):
	frappe.db.sql("delete from `tabSingles` where doctype='Livestock Settings' and field=%s", FIELD)
	if value is not None:
		frappe.db.sql(
			"insert into `tabSingles` (doctype, field, value) values ('Livestock Settings', %s, %s)", (FIELD, value)
		)


def set_carry_over(test, on):
	"""Set the switch for the rest of `test` (a TestCase); restored by its cleanup."""
	prev = read_setting(FIELD)
	_write("1" if on else "0")
	test.addCleanup(_write, prev)
