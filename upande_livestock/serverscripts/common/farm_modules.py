# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""FARM-TYPE: which farm modules this site runs — dairy, beef — until onboarding sets a farm type.

One app serves a dairy farm (Kaitet) and a beef farm (Mutara). Each keeps only
its own screens, settings and event types in view; what both farms use (and
insurance, which either may take up) is always shown. The answer today comes
from `patches._farm_type.is_dairy_site` (milk on record, or milking herds
named in Settings); the onboarding farm-type flag will replace that one call.

- `dairy`: milking, milk quality, colostrum/antibiotic milk, the lactation and
  dry-herd moves, drying off, the dairy targets, the Milker.
- `beef`: feedlot bands, costs and labour, paddocks, shoats, forecast, bull
  performance, the birth window, the daily report.

Read once per request (`frappe.local` cache): the settings layout and the
event-type helpers ask for every field and row they look at.
"""

import frappe

#: Event types only a dairy farm records. On a beef site they are not offered
#: anywhere (menus, phone, Settings → Events); the server still records one a caller sends.
DAIRY_EVENT_TYPES = ("Milking", "Drying Off")

#: Roles only a dairy farm has: the Milker, and the milk lab. A beef site's
#: role pickers leave them out.
DAIRY_ROLES = ("Livestock Milker", "Livestock Quality")

#: Livestock Settings fields only a dairy site shows (Settings page). Fields
#: only, never breaks: the layout keeps every tab and section in place and
#: drops the ones left empty, so a shared field under a dairy tab (the calving
#: alert lead under Notifications) stays where it is. Insurance (cover, claims,
#: the insured-sale gate) is not here: either farm may insure. Nor is what the
#: CEO culling chain both farms run needs configured: the insured-sale gate and
#: invoice alert roles, the sale tax template its sale invoice takes, and the print
#: branding on its Disposal Approval Form.
DAIRY_SETTINGS = frozenset({
	# Lactation cycle and the dry herd
	"milking_herds", "high_yield_herd", "post_calving_herd",
	"high_yield_days_from_conception", "low_yield_herd", "low_yield_days",
	"drying_off_herd", "steamer_herd", "steamer_days_from_heifers",
	"steamer_days_from_lactation", "heifer_dry_off_before_calving_days",
	# Feeding sessions (half-day / full-day feeding with a second-session reminder)
	"second_session_reminder_time",
	# Milk quality, milk price and the milk stores
	"custom_milk_quality_capture", "custom_quality_required_at_milking",
	"custom_quality_required_in_lab", "custom_quality_scc_ceiling",
	"custom_quality_aflatoxin_limit_ppt", "custom_quality_antibiotics_fail",
	"custom_quality_resazurin_min_score",
	"custom_default_milk_price", "custom_milk_price_per_kg", "custom_milk_item",
	"custom_milking_stock_entry_type", "custom_milk_target_warehouse",
	"custom_milk_discard_warehouse", "custom_antibiotic_milk_warehouse",
	"custom_milk_business_unit", "custom_milk_income_account", "sire_item_group",
	# Calf assets and asset appreciation (the dairy's herd register)
	"create_calf_asset", "calf_asset_item",
	"calf_asset_category", "calf_asset_location", "calf_asset_value", "calf_asset_naming_series",
	"appreciation_enabled", "appreciation_account", "appreciation_min_change",
	"appreciation_allow_decrease", "appreciation_frequency", "appreciation_hour",
	"appreciation_matrix",
	# Bull calves: cull after birth, purpose, price
	"cull_bulls_after_birth", "bull_cull_max_days",
	"bull_cull_warn_percent", "bull_purpose", "bull_price_per_kg",
	# Milk production and lactation targets
	"custom_target_prod_group1", "custom_target_prod_group2",
	"custom_target_prod_group3", "custom_target_prod_average", "custom_target_mafc_group1",
	"custom_target_mafc_group2", "custom_target_mafc_group3", "custom_target_dim",
	"custom_target_preg_100dim", "custom_target_not_preg_200dim",
	# Phone: offline milkings
	"allow_offline_milking_grace",
	# Switches the merge added for the dairy's sake: a beef farm runs both on, as it
	# always did (settle_beef_settings_by_farm_type stores the window on; carry-over
	# defaults on), so only the dairy, which may choose, sees them.
	"birth_window_enforced", "feed_day_carry_over",
})

#: Livestock Settings fields only a beef site shows.
BEEF_SETTINGS = frozenset({
	"shoat_gestation_days",
	"gestation_window_min_days", "gestation_window_max_days",
	"allow_retro_pregnancy_diagnosis",
	"cow_herd", "weighing_interval_days", "weighing_grace_days",
	"target_exit_weight_kg", "forecast_horizon_weeks",
	"calf_separation_age_days", "breeding_bull_min_age_months",
	"bull_service_window_days", "stage_weaner_kg", "stage_grower_kg", "stage_finisher_kg",
	"default_service_type", "conception_window_days", "kinship_check", "weight_bands_html",
	"dm_intake_pct", "adg_min_kg", "adg_max_kg", "adg_min_weighings",
	"adg_min_span_days", "paddock_graze_days", "paddock_rest_days",
	"premanufacture_concentrate", "feed_by_head_count",
	"labour_rate_feedlot_workers", "labour_rate_herders",
	"labour_rate_other",
})


#: Tab and section labels a beef site reads instead: the dairy's layout keeps a few
#: shared fields under a dairy heading (the herd tables under "Lactation Cycle",
#: the feed cover days under "Milk Quality"); on a beef site the heading says what
#: is left under it, in Mutara's own words where it had them.
BEEF_LABELS = {
	"sb_lactation": "D · Breeding Herds",
	"tab_dairy": "Feed Cover & Backdating",
	"sb_milk_quality": "Feed Cover",
	"custom_dairy_section": "Feed Stock",
}


def _dairy() -> bool:
	cached = getattr(frappe.local, "livestock_dairy_site", None)
	if cached is None:
		from upande_livestock.patches._farm_type import is_dairy_site

		cached = bool(is_dairy_site())
		frappe.local.livestock_dairy_site = cached
	return cached


def dairy_on() -> bool:
	"""Does this farm run the dairy module?"""
	return _dairy()


def beef_on() -> bool:
	"""Does this farm run the beef module?"""
	return not _dairy()


def modules() -> dict:
	"""{"dairy": bool, "beef": bool} — the flags the desk and the phone read."""
	return {"dairy": dairy_on(), "beef": beef_on()}


def setting_shown(fieldname: str) -> bool:
	"""Is this Livestock Settings field this farm's? Shared fields always are."""
	if fieldname in DAIRY_SETTINGS:
		return dairy_on()
	if fieldname in BEEF_SETTINGS:
		return beef_on()
	return True


def layout_label(fieldname: str, label):
	"""The label this farm type shows for a tab or section break."""
	if not dairy_on() and fieldname in BEEF_LABELS:
		return BEEF_LABELS[fieldname]
	return label


def off_event_types() -> frozenset:
	"""Event types this farm type does not offer (not a farm switch: the other farm type's)."""
	return frozenset() if dairy_on() else frozenset(DAIRY_EVENT_TYPES)


def off_roles() -> frozenset:
	"""Roles this farm type does not use, left out of role pickers."""
	return frozenset() if dairy_on() else frozenset(DAIRY_ROLES)


def forget():
	"""Drop this request's cached answer (tests that switch the farm type)."""
	frappe.local.livestock_dairy_site = None
