# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""The default "Sale of an insured animal waits for". Written only where nothing is stored.

(Loss scenarios are gone: the Claim route of culling replaced them. See `migrate_losses_to_claims`.)
"""

import frappe

from upande_livestock.serverscripts.common.loss import DEFAULT_GATE
from upande_livestock.serverscripts.common.timings import read_setting


def execute():
	if read_setting("sale_waits_for") in (None, ""):
		frappe.db.set_single_value("Livestock Settings", "sale_waits_for", DEFAULT_GATE)
	frappe.clear_cache(doctype="Livestock Settings")
