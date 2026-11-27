# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Feed colostrum or milk to picked calves, from the handset.

A frozen, idempotent path over `feeding.feed_calf_milk`, like `record_feeding`:
the phone records WHICH calves and how much; the stock entry, the cost centre
and the per-calf Feeding events are the server's. A send repeated under the same
client_ref returns the first answer and feeds nothing twice.
"""

import frappe

from upande_livestock.serverscripts.common.envelope import as_dict, guard_stock, run
from upande_livestock.serverscripts.common.idempotency import idempotent
from upande_livestock.serverscripts.feeding.feed_calf_milk import feed_calf_milk


@frappe.whitelist()
@idempotent
def record_calf_milk(payload=None):
	def go():
		guard_stock("Stock Entry")
		return feed_calf_milk(as_dict(payload))

	return run(go, "livestock mobile record_calf_milk failed")
