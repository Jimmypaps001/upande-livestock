# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Read a Gallagher scale file and say what it holds; writes nothing (weights/gallagher_import)."""

import frappe

from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run
from upande_livestock.serverscripts.weights import gallagher_import as g


@frappe.whitelist()
def gallagher_preview(payload):
	"""Read a scale file and say what it holds. Writes nothing.

	payload: {filename, content (base64) | file_url, herds?: [herd, ...],
	date_order?: "auto" | "mdy" | "dmy"}
	"""

	def go():
		guard_read("Livestock Weight Record")
		d = as_dict(payload)
		return g.public(g.analyse(*g.load_file(d), herds=d.get("herds"), date_order=d.get("date_order")))

	return run(go, "livestock gallagher preview failed")
