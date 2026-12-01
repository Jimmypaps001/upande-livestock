# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Breeding, husbandry, age and interval timing parameters, read from Livestock
Settings.

Every default here equals the value that was previously hardcoded — either in
the Livestock Event controller (the first eleven) or in public/js/animal_event.js
(the rest, consumed by upande_livestock.serverscripts.common.guards) — so an unconfigured
site behaves exactly as before.

A setting of 0 is honoured, not treated as unset — that is how
post_calving_min_service_days and post_abortion_min_service_days are disabled.
See livestock_settings.py for the zero-rejection rule that applies to every
other TIMING_DEFAULTS field, including all nine age/interval fields: unlike
the two disable-capable pair, none of "0 months minimum age" or "0 days
minimum interval" is ever a real configuration.

These 20 fields deliberately live in one dict rather than several that could
drift apart: every Int consumer — the seeder below (via ALL_TIMING_DEFAULTS),
the zero-rejection validation in livestock_settings.py, get_timing(), and
livestock_guards.AGE_RULES/INTERVAL_RULES — reads its defaults from here, so
adding or changing an Int field happens exactly once.

default_calf_herd_min_age and default_calf_herd_max_age are NOT in
TIMING_DEFAULTS, on purpose: they are Float fields (fractional months are
meaningful — "2.5 months"), and get_timing() unconditionally cint()s its
result, which would silently truncate them. default_calf_herd_min_age's real
default is also 0, and ZERO_IS_INVALID derives its members from TIMING_DEFAULTS
minus the two disable-capable fields — including a Float 0 default in
TIMING_DEFAULTS would make it wrongly rejected as "cannot be 0" the first time
anyone saves the real default back unchanged. They live in the separate
FLOAT_TIMING_DEFAULTS dict below instead, which only the seeder consumes (via
read_setting/frappe.db.set_single_value, both type-agnostic) — never
get_timing() or ZERO_IS_INVALID.

ALL_TIMING_DEFAULTS merges both and is the one thing that must stay in sync
with every Int/Float field on the Livestock Settings DocType — see
test_every_int_or_float_field_is_covered_by_the_seeding_structure in
test_livestock_timings.py, which walks the doctype meta against this dict
rather than a hand-maintained field list, so a future field silently escaping
both dicts (as these four once did) fails loudly instead of shipping unseeded.
"""

import frappe
from frappe.utils import cint

#: Numeric Livestock Settings that are not timings and are not seeded: the
#: farm's production, fertility and youngstock targets and its calf-feeding
#: rules, carried from the live site's first settings design. A blank target is
#: "no target", not a default to invent.
NOT_TIMINGS = (
	"custom_target_prod_group1",
	"custom_target_prod_group2",
	"custom_target_prod_group3",
	"custom_target_prod_average",
	"custom_target_dim",
	"custom_target_calving_interval",
	"custom_target_first_insem",
	"custom_target_days_open",
	"custom_target_straws_per_preg",
	"custom_target_growth_gday",
	"custom_colostrum_day1_pct_of_birth_weight",
	"custom_colostrum_days2to5_pct_of_body_weight",
	"custom_milk_feeding_pct_of_body_weight",
	"custom_weaning_start_day",
	"custom_weaning_complete_day",
	# Not timings either: the hour of day appreciation runs, and two milk-quality
	# limits that common/milk_quality_test defaults itself.
	"appreciation_hour",
	"custom_quality_aflatoxin_limit_ppt",
	"custom_quality_resazurin_min_score",
)

TIMING_DEFAULTS = {
	"post_calving_min_service_days": 45,
	"post_calving_optimal_service_days": 60,
	"post_abortion_min_service_days": 30,
	"gestation_period_days": 280,
	"shoat_gestation_days": 150,
	"pregnancy_check_days_after_service": 35,
	"heat_cycle_days": 21,
	"diagnosis_earliest_days": 21,
	"diagnosis_latest_days": 70,
	"gestation_short_warning_days": 260,
	"gestation_long_warning_days": 300,
	# The birth window (common/birth_window): a birth is recorded against a
	# service only when it falls between service + min and service + max days.
	# Cattle only — sheep and goats are kept by number and have no calving flow.
	"gestation_window_min_days": 270,
	"gestation_window_max_days": 295,
	"calving_alert_lead_days": 7,
	# Age/interval guard thresholds (upande_livestock.serverscripts.common.guards). These
	# seven predate a later change and were, until now, excluded from this dict — which
	# meant they got none of the protection below: an unset field silently
	# read back as 0 (see ensure_livestock_timing_defaults) once anything
	# saved Livestock Settings, disabling every age/interval guard.
	"min_service_age_months": 15,
	"min_calving_age_months": 24,
	"min_calving_interval_days": 270,
	"min_vaccination_interval_days": 21,
	"min_deworming_interval_days": 90,
	"min_hoof_trimming_interval_days": 90,
	"min_weight_recording_interval_days": 7,
	# Dehorning age window (currently enforced client-side only, in
	# public/js/livestock_event.js — no server-side guard exists yet; adding
	# one is a separate decision, tracked as a follow-up, not part of this
	# fix). Int-shaped and zero-invalid exactly like the seven above, so they
	# belong in this dict for the same reason.
	"min_dehorning_age_months": 1,
	"max_dehorning_age_months": 6,
	# Herd-movement thresholds. Every one is a day count on which 0 means
	# nothing real — a bull culled 0 days after birth, a cow flagged open the
	# day she calves — so they belong here rather than in the disable-capable
	# set, and the values match the DocType's own defaults so a seeded site and
	# a fresh install agree.
	"bull_cull_max_days": 14,
	"heifer_dry_off_before_calving_days": 90,
	"high_yield_days_from_conception": 120,
	"low_yield_days": 60,
	"steamer_days_from_heifers": 90,
	"steamer_days_from_lactation": 60,
	"max_open_days": 200,
	# Weighing cadence for herds ticked "weigh monthly". An animal is overdue
	# once it has gone more than interval + grace days without a weighing. The
	# interval cannot be 0; the grace can (no slack) — see ZERO_MEANS_DISABLED.
	"weighing_interval_days": 30,
	"weighing_grace_days": 5,
	# Production forecast horizon (serverscripts/forecast). Zero weeks is not a
	# forecast, so it stays out of ZERO_MEANS_DISABLED.
	"forecast_horizon_weeks": 12,
	# Health files. Both are lines the farm draws about its own record-keeping
	# rather than about an animal's biology, and 0 on either legitimately means
	# "do not tell me" — so both are in ZERO_MEANS_DISABLED, which is what keeps
	# them out of ZERO_IS_INVALID while still being seeded like everything else.
	"health_case_concern_days": 21,
	"health_case_stale_days": 7,
	# Beef herd. The age a calf leaves its mother (0 switches the alert off), the
	# age a male counts as a possible sire, and the days either side of a perceived
	# conception date in which a bull must have shared the female's herd.
	# FARM-TYPE: 0 (off) by default. A dairy farm (Kaitet) takes calves off their
	# dams at birth into calf herds, and a non-zero age would also take every
	# young calf off its herd's fed head count (calf_separation.is_suckling). A
	# beef farm that runs calves with their mothers sets it (Mutara: 210).
	"calf_separation_age_days": 0,
	"breeding_bull_min_age_months": 18,
	"conception_window_days": 10,
	# Beef growth ladder (a male not kept for breeding), liveweight kg at which each
	# stage starts. The Fattening herd bands override the grower/finisher cut-offs
	# when the farm has three; market starts at Target Exit Weight.
	"stage_weaner_kg": 150,
	"stage_grower_kg": 250,
	"stage_finisher_kg": 350,
	# A bull who served within this many days is "in breeding cycle", else "at rest".
	"bull_service_window_days": 60,
	# Feed projection (serverscripts/projection): weighings needed before an animal is
	# projected at its own gain, and the paddock rotation the "enough paddocks" check assumes.
	"adg_min_weighings": 2,
	"adg_min_span_days": 30,
	"paddock_graze_days": 7,
	"paddock_rest_days": 35,
}

#: How often each event comes round, or when it falls due: the Livestock
#: Settings timings that govern it, shown and edited beside the event's Enabled
#: switch on Settings → Events. These are the same fields the guards, alerts
#: and due dates read — the Events screen is a second door onto them, not a
#: second copy. An event with none (Feeding, Movement, Treatment...) is
#: recorded when it happens and has no "how often".
EVENT_TIMINGS = {
	"Pregnancy Diagnosis": (
		"pregnancy_check_days_after_service", "diagnosis_earliest_days", "diagnosis_latest_days",
	),
	"Heat Detection": ("heat_cycle_days",),
	"Service": (
		"post_calving_min_service_days", "post_calving_optimal_service_days",
		"post_abortion_min_service_days", "min_service_age_months",
	),
	"Calving": (
		"gestation_period_days", "calving_alert_lead_days",
		"min_calving_interval_days", "min_calving_age_months",
	),
	"Birth": ("gestation_window_min_days", "gestation_window_max_days"),
	"Vaccination": ("min_vaccination_interval_days",),
	"Deworming": ("min_deworming_interval_days",),
	"Hoof Trimming": ("min_hoof_trimming_interval_days",),
	"Dehorning": ("min_dehorning_age_months", "max_dehorning_age_months"),
	"Weight Recording": (
		"weighing_interval_days", "weighing_grace_days", "min_weight_recording_interval_days",
	),
}

# Float counterparts of TIMING_DEFAULTS: seeded the same way (see
# ensure_livestock_timing_defaults), but deliberately excluded from
# TIMING_DEFAULTS itself — see the module docstring for why forcing them
# through get_timing()/ZERO_IS_INVALID would be wrong.
FLOAT_TIMING_DEFAULTS = {
	"default_calf_herd_min_age": 0.0,
	"default_calf_herd_max_age": 2.0,
	# Bulk tank somatic cell count, in thousands of cells per ml, above which a
	# reading is worth saying something about. 400 is the EU bulk limit and what
	# most Kenyan creameries price against. A Float rather than an Int because
	# it is a threshold on a measurement, not a count of days — and here rather
	# than in TIMING_DEFAULTS because get_timing() cint()s and ZERO_IS_INVALID
	# would refuse the 0 that legitimately means "do not check".
	"custom_quality_scc_ceiling": 400.0,
	# Weight at which a bull counts as ready for sale in the production forecast.
	"target_exit_weight_kg": 450.0,
	# Days of concentrate cover below which the farm wants to be told. Seven,
	# because this farm mixes weekly: less than a week of cover means the next
	# mix cannot wait for the next mixing day, which is the moment worth a
	# warning rather than the moment the bin is empty. A Float because cover is
	# a measurement and half a day of it is a real answer, and here rather than
	# in TIMING_DEFAULTS because 0 legitimately means "do not check".
	"custom_concentrate_cover_days": 7.0,
	# Feed projection: dry-matter intake as a share of live weight, and the low and high daily
	# gain (kg) of the projection's range.
	"dm_intake_pct": 4.0,
	"adg_min_kg": 0.7,
	"adg_max_kg": 1.2,
}

# The single structure the seeder (and its enforcing test) walk. Not consumed
# by get_timing() or ZERO_IS_INVALID — both stay scoped to TIMING_DEFAULTS.
ALL_TIMING_DEFAULTS = {**TIMING_DEFAULTS, **FLOAT_TIMING_DEFAULTS}


def read_setting(fieldname):
	"""The raw stored value of a Livestock Settings field, or None if never set.

	Deliberately NOT `frappe.db.get_single_value()`: that helper casts its
	result by fieldtype, so an unset Int field comes back as `cint(None)` == 0
	— indistinguishable from a deliberately configured zero, which would make
	every default in this module unreachable and would make `0` un-honourable.

	Shared with `upande_livestock.install.ensure_livestock_timing_defaults`,
	which needs the same "is this row really absent" answer to decide what to
	seed without ever overwriting a farm's configured value.
	"""
	rows = frappe.db.sql(
		"select `value` from `tabSingles` where doctype=%s and field=%s",
		("Livestock Settings", fieldname),
	)
	return rows[0][0] if rows else None


def get_timing(key):
	"""The configured value for `key`, or its documented default.

	Raises KeyError on an unknown key, so a typo fails loudly rather than
	silently behaving as 0.
	"""
	default = TIMING_DEFAULTS[key]
	value = read_setting(key)
	if value in (None, ""):
		return default
	return cint(value)
