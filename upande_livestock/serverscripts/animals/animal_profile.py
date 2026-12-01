# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""One animal's whole life, as the Animals page draws it.

The page was built against a sample: real Kaitet register numbers and real herd
names, so the layout met "12 MONTHS-SERVICE (BULLYING HEIFERS)" before a farm
did, but invented figures. This is the same shapes, filled from the record.

HER TIMELINE IS HER EVENTS, not a summary of them. Every milestone here is one
Livestock Event that somebody submitted, on the date they submitted it for —
which is why a backdated calving appears where it happened rather than where it
was typed. The herd bands underneath come from the Movement events, so a gap in
them is a gap in what the farm recorded, not something smoothed over.

WHAT IS NOT KNOWN IS NULL, NEVER ZERO. A heifer who has never been served has
no conception rate; reporting 0% would read as a cow who has failed every
service, which is the opposite of the truth and exactly the figure somebody
culls on.

Read-guarded on Animal.
"""

from itertools import pairwise

import frappe
from frappe.utils import add_days, date_diff, flt, getdate, today

from upande_livestock.serverscripts.common import animal_stage, asset_cover, livestock_sire, thumbs
from upande_livestock.serverscripts.common.envelope import as_dict, guard_read, run
from upande_livestock.serverscripts.common.gain import adg_between, herd_target_adg, weights_for, weights_for_many

RETIRED = animal_stage.RETIRED

#: Which event types earn a mark on the timeline, and what to call them.
MILESTONES = {
	"Birth": ("birth", "Born"),
	"Movement": ("movement", "Moved"),
	"Service": ("service", "Served"),
	"Pregnancy Diagnosis": ("confirmed", "Checked"),
	"Calving": ("calving", "Calved"),
	"Abortion": ("abortion", "Lost the pregnancy"),
	"Drying Off": ("drying", "Dried off"),
	"Check Up": ("health", "Seen"),
	"Health Case": ("health", "Case opened"),
	"Weight Recording": ("weight", "Weighed"),
	"Vaccination": ("health", "Vaccinated"),
	"Deworming": ("health", "Dewormed"),
	"Cull Review": ("health", "Marked for review"),
}


@frappe.whitelist()
def animal_profile(payload=None):
	"""Everything the Animals page shows about one animal."""

	def go():
		guard_read("Animal")
		d = as_dict(payload)
		name = (d.get("animal") or "").strip()
		if not name:
			frappe.throw(frappe._("Select an animal."))
		a = frappe.db.get_value(
			"Animal", name,
			["name", "burn_name", "sex", "current_herd", "breed", "date_of_birth", "dob_basis",
			 "status", "disabled", "image", "dam", "sire_name", "sire_link", "repro_status", "species",
			 "stream", "last_weight_kg", "sire"],
			as_dict=True)
		if not a:
			frappe.throw(frappe._("{0} is not an animal on this farm.").format(name))

		events = frappe.get_all(
			"Livestock Event",
			filters={"animal": name, "docstatus": 1},
			fields=["name", "event_type", "event_date", "current_herd", "new_herd",
			        "service_type", "sire", "sire_link", "semen_item", "diagnosis_result", "expected_calving_date",
			        "custom_calving_outcome", "abortion_cause", "remarks", "date_basis", "custom_is_backdated"],
			order_by="event_date asc, creation asc",
		)

		last_calving = _last(events, "Calving")
		expected = _expected_calving(events)
		cycle = _cycle(a, events, last_calving, expected)
		gain = _gain(name, a)
		spells = _spells(a, events)
		_decorate_male_cycle(cycle, a, gain, events)

		cover = asset_cover.cover_for_animal(name)
		return {
			"ok": True,
			"id": a.name,
			"name": a.burn_name or a.name,
			"sex": a.sex,
			"herd": a.current_herd or "no herd",
			"breed": a.breed,
			"bornOn": str(a.date_of_birth) if a.date_of_birth else None,
			"bornEstimated": a.dob_basis == "Estimate",
			"status": a.status,
			"stage": cycle["stage"],
			"photo": a.image,
			"thumb": thumbs.existing_thumb(a.image) if a.image else None,
			"species": a.species,
			"cover": cover["state"],
			"coverDetail": cover,
			"dam": a.dam,
			# With its code when the sire is a record ("Dolmen · NL734970583").
			# The A.I. sire (Livestock Sire, Kaitet), else the name written in, else
			# the farm's own bull (`sire`, a Link to Animal, natural service).
			"sire": livestock_sire.label_of(a.get("sire_link")) or a.sire_name or a.get("sire"),
			"sireAnimal": a.get("sire") or None,
			"lastCalving": last_calving,
			"lastService": _last_service(events),
			"expectedCalving": expected,
			"cycle": cycle,
			"kpis": _kpis(name, events, a),
			"milestones": _milestones(events),
			"spells": spells,
			"gain": gain,
		}

	return run(go, "livestock animal_profile failed")


def _latest_kg(a, gain):
	"""The Animal's last_weight_kg (kept current by the weight record, and what the
	phone's stage uses), else the latest weighing."""
	if flt(a.last_weight_kg) > 0:
		return flt(a.last_weight_kg)
	for point in reversed(gain["trend"]):
		if point["weight_kg"]:
			return point["weight_kg"]
	return None


def _decorate_male_cycle(cycle, a, gain, events):
	"""Give a male his own cycle: a weight ladder, or the breeding bull's status.

	`animal_stage.cycle` already chose his stage from `last_weight_kg`; the
	weighings may be newer than that field, so the stage is re-read from the
	latest weighing, and the growth figures (kg, next stage, progress, daily
	gain, days on feed) are attached. A bull gets his classification and
	"At rest" / "In breeding cycle" instead.
	"""
	if a.sex != "Male" or cycle["kind"] == "retired":
		return
	if cycle["kind"] == "bull":
		cycle["bull"] = animal_stage.bull_status(a.name, a.current_herd)
		return
	kg = _latest_kg(a, gain)
	pos = animal_stage.growth_position(kg)
	if not pos:
		cycle["growth"] = None
		return
	cycle.update(kind="growth", stage=pos["stage"])
	adg = gain["herd_adg"] if gain["herd_adg"] is not None else gain["lifetime_adg"]
	to_go = (pos["nextKg"] - kg) if pos["nextKg"] else None
	on_feed = None
	# days on feed: since the Movement that put him in his Fattening herd (unknown, not
	# his age, when that move was never recorded)
	if a.current_herd and frappe.db.get_value("Herds", a.current_herd, "herd_class") == "Fattening":
		into = [e.event_date for e in events
		        if e.event_type == "Movement" and e.new_herd == a.current_herd and e.event_date]
		if into:
			on_feed = date_diff(today(), getdate(into[-1]))
	if pos["nextStage"]:
		cycle["nextUp"] = "Reaches %s at %s kg" % (pos["nextStage"], round(pos["nextKg"]))
	cycle["growth"] = {
		"kg": round(kg, 1), **pos,
		"adg": adg if adg is None else round(adg, 3),
		"daysToNext": round(to_go / adg) if (to_go and adg and adg > 0) else None,
		"daysOnFeed": on_feed,
		"weighedOn": gain["trend"][-1]["date"] if gain["trend"] else None,
	}


def _gain(name, a):
	"""Weight and daily-gain trend. ADG is null until two weighings exist.

	`trend` has one point per weighing: the weight, and the gain since the
	weighing before it (null for the first). `lifetime_adg` is birth weight (or
	first weighing) to the latest; `herd_adg` is from the first weighing in the
	current herd.
	"""
	points = weights_for(name)
	trend = []
	for i, (day, kg) in enumerate(points):
		trend.append({
			"date": str(day),
			"weight_kg": kg,
			"adg_kg": adg_between(points[i - 1:i + 1]) if i else None,
		})
	herd_points = weights_for_many([name], herd=a.current_herd)[name] if a.current_herd else []
	lifetime = adg_between(points)
	in_herd = adg_between(herd_points)
	return {
		"trend": trend,
		"lifetime_adg": round(lifetime, 3) if lifetime is not None else None,
		"herd_adg": round(in_herd, 3) if in_herd is not None else None,
		"target_adg_kg": herd_target_adg(a.current_herd),
	}


def _last(events, event_type):
	dates = [str(e.event_date) for e in events if e.event_type == event_type and e.event_date]
	return dates[-1] if dates else None


def _expected_calving(events):
	"""The date the farm is actually watching for, if she is carrying.

	Read off the pregnancy rather than re-derived from the service date plus a
	gestation constant: a vet may have corrected it by hand, and re-deriving
	would quietly overrule the correction.
	"""
	for e in reversed(events):
		if e.event_type == "Calving":
			return None          # the pregnancy that expected one is over
		if e.expected_calving_date:
			return str(e.expected_calving_date)
	return None


def _cycle(a, events, last_calving, expected):
	"""Where she stands in the loop between one calving and the next.

	The rule lives in common/animal_stage, shared with the phone's sync.
	"""
	return animal_stage.cycle(a, animal_stage.facts_from_events(events), expected)


def _kpis(name, events, a):
	"""Her figures. Null where the farm has not recorded enough to say."""
	calvings = [str(e.event_date) for e in events if e.event_type == "Calving" and e.event_date]
	services = sum(1 for e in events if e.event_type == "Service")
	abortions = sum(1 for e in events if e.event_type == "Abortion")
	conceptions = sum(
		1 for e in events
		if e.event_type == "Pregnancy Diagnosis" and e.diagnosis_result == "Confirmed")

	interval = None
	if len(calvings) >= 2:
		gaps = [date_diff(getdate(b), getdate(x)) for x, b in pairwise(calvings)]
		interval = round(sum(gaps) / len(gaps))

	year_ago = add_days(today(), -365)
	treatments = frappe.db.count("Livestock Event", {
		"animal": name, "docstatus": 1, "event_date": [">=", year_ago],
		"event_type": ["in", ("Check Up", "Health Case", "Vaccination", "Deworming")],
	})

	return {
		"parity": len(calvings),
		"services": services,
		"conceptions": conceptions,
		"abortions": abortions,
		# Null, not zero: a heifer who has never been served has no rate, and
		# 0% reads as a cow who has failed every service.
		"conceptionRate": round(conceptions * 100.0 / services) if services else None,
		"calvingInterval": interval,
		# Per-animal milk is not recorded on this farm — Milk Recording is per
		# herd per session — so these stay null rather than inventing a share.
		"lactationYield": None,
		"yieldIndex": None,
		"treatments": treatments,
	}


def _sire_of(e, items):
	"""Who the insemination was by, as the farm wrote it.

	A Service keeps its bull as free text (`sire`), because the farm's semen is
	not stocked as Items. `semen_item` is the other way a service can name him,
	when the straw was issued from the store. THE TEXT WAS NEVER READ HERE, which
	is why an animal's page showed an A.I. with no bull and no date of its own.
	"""
	linked = livestock_sire.label_of(e.get("sire_link"))
	if linked:
		return linked
	text = (e.sire or "").strip()
	if text:
		return text
	return (items.get(e.semen_item) or e.semen_item or "").strip() or None


def _semen_names(events):
	codes = {e.semen_item for e in events if e.event_type == "Service" and e.semen_item}
	if not codes:
		return {}
	return {r.name: r.item_name for r in frappe.get_all(
		"Item", filters={"name": ["in", list(codes)]}, fields=["name", "item_name"])}


def _last_service(events):
	"""Her newest insemination: when, by whom, and how."""
	items = _semen_names(events)
	for e in reversed(events):
		if e.event_type == "Service" and e.event_date:
			return {"on": str(e.event_date), "sire": _sire_of(e, items), "type": e.service_type or None,
			        "estimated": e.date_basis == "Estimate"}
	return None


def _milestones(events):
	out = []
	items = _semen_names(events)
	for e in events:
		if not e.event_date:
			continue
		spec = MILESTONES.get(e.event_type)
		if not spec:
			continue
		kind, label = spec
		detail = None
		if e.event_type == "Movement" and e.new_herd:
			detail = f"{e.current_herd or 'nowhere'} → {e.new_herd}"
		elif e.event_type == "Service" and (e.service_type or _sire_of(e, items)):
			sire = _sire_of(e, items)
			detail = " · ".join(x for x in (e.service_type, f"by {sire}" if sire else None) if x)
		elif e.event_type == "Pregnancy Diagnosis" and e.diagnosis_result:
			detail = e.diagnosis_result
		elif e.event_type == "Calving" and e.custom_calving_outcome:
			detail = e.custom_calving_outcome
		elif e.event_type == "Abortion" and e.abortion_cause:
			detail = e.abortion_cause
		elif e.remarks:
			detail = e.remarks[:120]
		out.append({"kind": kind, "on": str(e.event_date), "label": label, "detail": detail,
		            "estimated": e.date_basis == "Estimate",
		            # Entered after the day it describes: the page badges it.
		            "backdated": bool(e.get("custom_is_backdated"))})
	return out


def _spells(a, events):
	"""The stretches of her life spent in one herd, from the moves themselves.

	A gap is a gap in what the farm recorded, not something smoothed over: if
	her first Movement is dated after her birth, the band starts at the move.

	THE LAST BAND IS WHERE SHE ACTUALLY IS, which is not always where her last
	Movement put her. 64 animals on this site stand in a herd their movement
	history does not account for — the register load and the holding-herd sweep
	wrote `current_herd` directly, so the moves were never recorded. Drawing the
	band from the last move would show a cow in Lactating group 1 while she is
	standing in STEAMERS. The band says where she is and `unrecorded` says the
	move behind it was never written down, so the gap is visible rather than
	papered over.
	"""
	moves = [e for e in events if e.event_type == "Movement" and e.new_herd and e.event_date]
	spells = []
	if moves:
		first = moves[0]
		if first.current_herd and a.date_of_birth:
			spells.append({"herd": first.current_herd, "from": str(a.date_of_birth),
			               "to": str(first.event_date), "unrecorded": False})
		for i, m in enumerate(moves):
			nxt = moves[i + 1] if i + 1 < len(moves) else None
			spells.append({"herd": m.new_herd, "from": str(m.event_date),
			               "to": str(nxt.event_date) if nxt else None, "unrecorded": False})
	elif a.current_herd:
		spells.append({"herd": a.current_herd,
		               "from": str(a.date_of_birth) if a.date_of_birth else None,
		               "to": None, "unrecorded": False})

	spells = [s for s in spells if s["from"]]

	if a.current_herd and spells and spells[-1]["herd"] != a.current_herd:
		spells[-1]["to"] = spells[-1]["to"] or str(getdate(today()))
		spells.append({"herd": a.current_herd, "from": spells[-1]["to"],
		               "to": None, "unrecorded": True})
	return spells
