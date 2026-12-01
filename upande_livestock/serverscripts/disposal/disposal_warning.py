# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The withdrawal warning the desk form shows before an exit is saved.

Split out of record_disposal.py: one endpoint per file, named for it
(tests/test_deployability.py).
"""

import frappe

from upande_livestock.serverscripts.common.envelope import guard_read
from upande_livestock.serverscripts.common.withdrawal import withdrawal_warning


@frappe.whitelist()
def disposal_warning(animal, disposal_date=None):
	"""The withdrawal warning the desk form shows before an exit is saved."""
	guard_read("Livestock Disposal")
	return withdrawal_warning(animal, disposal_date or frappe.utils.today())
