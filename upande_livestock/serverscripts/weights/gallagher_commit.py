# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Record every row a Gallagher scale file's preview calls ready (weights/gallagher_import)."""

import frappe

from upande_livestock.serverscripts.common.envelope import as_dict, guard, run
from upande_livestock.serverscripts.weights import gallagher_import as g


@frappe.whitelist()
def gallagher_commit(payload):
	"""Record every row the preview of the same file calls ready.

	payload: {filename, content (base64) | file_url, method?, herds?, date_order?}
	"""

	def go():
		guard("Livestock Weight Record")
		d = as_dict(payload)
		filename, content = g.load_file(d)
		found = g.analyse(filename, content, herds=d.get("herds"), date_order=d.get("date_order"))
		return g.record(found, method=d.get("method"), filename=filename)

	return run(go, "livestock gallagher commit failed")
