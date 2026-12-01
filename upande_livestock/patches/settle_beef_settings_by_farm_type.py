# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Store the calf-separation age and default service type by farm type, so this
upgrade changes neither a dairy nor a beef farm.

FARM-TYPE: the code defaults are now the dairy ones (separation 0 = off,
service A.I.). Before, they were the beef ones (210 days, Natural), and Mutara
may be running on those defaults with nothing stored. So, only where nothing
is stored:

* a dairy site (`_farm_type.is_dairy_site`): calf separation 0, A.I., birth
  window not enforced — what
  Kaitet has always done (a dairy calf leaves its dam at birth; cows are
  inseminated);
* any other site: calf separation 210, Natural, birth window enforced — what
  Mutara ran on until now.

A value someone already chose is kept.
"""

import frappe

from upande_livestock.patches._farm_type import is_dairy_site
from upande_livestock.serverscripts.common.timings import read_setting

DAIRY_VALUES = {"calf_separation_age_days": 0, "default_service_type": "A.I.", "birth_window_enforced": 0}
#: Mutara always refused a birth outside the window; the switch keeps that there.
BEEF_VALUES = {"calf_separation_age_days": 210, "default_service_type": "Natural", "birth_window_enforced": 1}


def execute():
	values = DAIRY_VALUES if is_dairy_site() else BEEF_VALUES
	meta = frappe.get_meta("Livestock Settings")
	for field, value in values.items():
		if not meta.has_field(field):
			continue
		if read_setting(field) in (None, ""):
			frappe.db.set_single_value("Livestock Settings", field, value)
	frappe.clear_cache(doctype="Livestock Settings")
