# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""livestock_feeds: split out of feeding.feed_nutrition (one endpoint per file); that module still
re-exports it, so the old dotted path resolves."""

import frappe
from frappe.utils import flt
from upande_livestock.serverscripts.common.envelope import guard_read, run


@frappe.whitelist()
def livestock_feeds():
	"""The feed library for the Ration Editor: raw feeds with their figures,
	feed items nobody has described yet, and the made feeds with COMPUTED ones."""

	# Shared helpers live with the module this was split from; imported at call time because that module re-exports this one.
	from upande_livestock.serverscripts.feeding.feed_nutrition import CORE_FIELDS, DM_NUTRIENTS, DbSource, _computed_row, is_complete

	def go():
		guard_read("Livestock Feed")
		from upande_livestock.serverscripts.feeding._concentrate import (
			any_herd_premanufactures,
			concentrate_items,
			premanufacture_concentrate_on,
		)
		from upande_livestock.serverscripts.feeding.feed_in_store import feed_item_group

		source = DbSource()
		made = set(concentrate_items())
		records = frappe.get_all(
			"Livestock Feed",
			fields=[
				"name as item_code", "feed_name", "category", "disabled", "nutrient_source",
				"analysed_on", "substitute_group", *CORE_FIELDS, *DM_NUTRIENTS,
			],
			order_by="feed_name asc",
		)
		feeds, recorded = [], set()
		for r in records:
			recorded.add(r.item_code)
			if r.disabled:
				continue
			is_made = r.category in ("Concentrate (made)", "Ration (made)") or r.item_code in made or bool(
				source.recipe(r.item_code)
			)
			row = {
				"item_code": r.item_code,
				"item_name": r.feed_name or r.item_code,
				"category": r.category,
				"is_made": is_made,
				"recorded": True,
				"has_data": is_complete(r),
				"nutrient_source": r.nutrient_source,
				"substitute_group": r.substitute_group or None,
				"dry_matter_pct": flt(r.dry_matter_pct),
				"cp_pct": flt(r.crude_protein_pct),
				"carbohydrate_pct": flt(r.carbohydrate_pct),
				"ndf_pct": flt(r.fibre_ndf_pct),
				"fat_pct": flt(r.fat_pct),
				"me_mj_per_kg": flt(r.energy_me_mj_per_kg),
			}
			if is_made:
				row["computed"] = True
				row.update(_computed_row(r.item_code, source))
			feeds.append(row)

		# Made feeds the farm has no record for still need a row: their numbers
		# are computed anyway.
		for code in sorted(made - recorded):
			if source.recipe(code):
				feeds.append(
					{
						"item_code": code, "item_name": source.name(code),
						"category": "Concentrate (made)", "is_made": True, "computed": True,
						"recorded": False,
						"nutrient_source": None, **_computed_row(code, source),
					}
				)

		group = feed_item_group()
		undescribed = [
			{"item_code": r.name, "item_name": r.item_name or r.name, "has_data": False}
			for r in frappe.get_all(
				"Item", filters={"item_group": group, "disabled": 0},
				fields=["name", "item_name"], order_by="item_name asc", limit=500,
			)
			if r.name not in recorded and r.name not in made and not source.recipe(r.name)
		]
		return {
			"ok": True,
			"feeds": feeds,
			"undescribed": undescribed,
			# The farm's switch, and whether any herd still eats a made
			# concentrate (`Herds.concentrate_mode`): the page offers
			# concentrates, and the concentrate target, on the second.
			"premanufacture_concentrate": premanufacture_concentrate_on(),
			"any_premanufacture": any_herd_premanufactures(),
		}

	return run(go, "livestock livestock_feeds failed")
