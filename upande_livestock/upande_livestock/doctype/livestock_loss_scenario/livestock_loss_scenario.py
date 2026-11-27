# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LivestockLossScenario(Document):
	"""Legacy. Last week's loss scenarios became ONE flow, the Claim route of culling
	(serverscripts/common/claims.py). Kept as read-only history; nothing reads it."""
