"""Record a calving and the calves it produced.

Guards Animal as well as Livestock Event: this creates animals."""

import frappe
from frappe import _

from upande_livestock.serverscripts.common import backdate, birth_window, retro_birth
from upande_livestock.serverscripts.common.employee import employee_or_throw
from upande_livestock.serverscripts.breeding.record_calf_births import record_calf_births
from upande_livestock.serverscripts.common.envelope import as_dict, guard, run
from upande_livestock.serverscripts.husbandry._shared import append_items


def _calf_row(calf, outcome, number=""):
	"""Normalise one incoming calf dict for record_calf_births."""
	# `number` is the book number settled by record_birth: the one the user typed
	# (validated) or the next free one. Whatever the payload carried is read only
	# by record_birth, never here.
	sentinel = (calf.get("name") or "").strip().upper() == "STILLBORN"
	tag = number
	# A missing number is NOT a stillbirth: it means "give it one". Death has to
	# be said, not inferred from a blank box.
	stillborn = (
		outcome != "Live Birth"
		or bool(calf.get("is_stillborn"))
		or sentinel
	)
	return {
		"tag": "" if stillborn else tag,
		"sex": calf.get("sex"),
		# The number identifies the calf; the name is what the farm calls her.
		"burn_name": (calf.get("burn_name") or "").strip() or tag,
		"birth_weight": calf.get("birth_weight"),
		"is_stillborn": 1 if stillborn else 0,
		"herd": calf.get("herd"),
		# record_calf_births reads all four off the row and stamps them on the
		# Birth event, which passes them to the Animal.
		"breed": calf.get("breed"),
		"health_status": calf.get("health_status"),
		"vet_remarks": calf.get("vet_remarks"),
		"photo": calf.get("photo"),
	}


def _is_stillborn(calf, outcome):
	return (
		outcome != "Live Birth"
		or bool(calf.get("is_stillborn"))
		or (calf.get("name") or "").strip().upper() == "STILLBORN"
	)


def settle_numbers(calves, outcome, event_date):
	"""One book number per calf, before anything is written.

	A number typed for a calf is validated and kept (O read as 0, upper-cased,
	zero-padded); a calf without one gets the next free number, stepping past any
	typed for its siblings, so twins come out consecutive. A taken or malformed
	number throws here, naming the animal that holds it, before a Calving exists.
	"""
	from upande_livestock.serverscripts.common import animal_id

	typed = {}
	for i, c in enumerate(calves):
		if _is_stillborn(c, outcome):
			continue
		raw = (c.get("book_number") or c.get("tag") or "").strip()
		# A bare letter is what an older phone left in the box.
		if raw and raw.upper() not in ("A", "B"):
			typed[i] = animal_id.validate_typed(
				raw, c.get("sex"), event_date, reserved=set(typed.values()))
	reserved = set(typed.values())
	out = {}
	for i, c in enumerate(calves):
		if _is_stillborn(c, outcome):
			continue
		if i in typed:
			out[i] = typed[i]
			continue
		n = animal_id.allocate(c.get("sex"), event_date)
		while n in reserved or animal_id.holder(n):
			n = animal_id.allocate(c.get("sex"), event_date)
		reserved.add(n)
		out[i] = n
	return out


@frappe.whitelist()
def record_birth(payload):
	"""Record a calving: a Calving Livestock Event + (for live births) one Animal
	record and a Birth event per calf. Ports the "Record Livestock Birth" Server
	Script into a permission-checked whitelist call. No Stock Entry involved.

	THE BIRTH WINDOW (common/birth_window). The dam must have a confirmed
	pregnancy, or a service that puts this birth inside the window; otherwise
	the answer is refused with `code` "birth_needs_service" and what the client
	needs to offer the retro path. A system-derived natural service is no
	longer invented here for a birth with no cause on record.

	THE RETRO PATH (common/retro_birth). `retro` = {service_date, service_type,
	sire / sire_animal / items or semen_item, herd (where she was that day),
	diagnosis: {diagnosis_date, ...} or none} back-records the service (and its
	diagnosis and herd) first, in this same request — all of it or none of it.

	A birth dated before today is stamped backdated, the calving and every
	Birth event alike, so no list reads it as a same-day record.
	"""

	def go():
		guard("Livestock Event")
		guard("Animal")
		d = as_dict(payload)
		dam_name = d.get("dam") or d.get("animal")
		if not dam_name:
			frappe.throw(_("Select the dam."))
		operator = employee_or_throw(d.get("operator"))
		# A calving is history like any other record: refused backdated while
		# the window is closed — unless she stands in a milking herd her records
		# do not support and this is the calving that settles it
		# (common/needs_backdating) — and stamped so the guards and the stock
		# treat it as history. The retro path (below) has its own gate
		# (birth_window.retro_refusal: a Livestock Manager, or the window open),
		# so it is not asked twice.
		event_date, is_backdated = backdate.resolve(d)
		backdate.assert_not_future(event_date, _("Birth date"))
		if not d.get("retro"):
			backdate.assert_allowed(is_backdated, dam_name, "Calving")
		outcome = d.get("outcome") or "Live Birth"
		related_pregnancy = d.get("related_pregnancy") or ""
		remarks = d.get("remarks") or ""
		calves = d.get("calves") or []
		if not isinstance(calves, list) or not calves:
			frappe.throw(_("Add at least one calf."))

		dam = frappe.get_doc("Animal", dam_name)
		numbers = settle_numbers(calves, outcome, event_date) if outcome == "Live Birth" else {}

		# `related_pregnancy` can name either link in the chain. A Diagnosis cannot
		# be stored on custom_related_pregnancy: _validate_pregnancy_link throws
		# unless it is a Service, so follow it to the Service it confirmed, which
		# is what that error's own hint tells a user to do.
		#
		# The sire is NOT resolved here. The app sends no related_pregnancy, and
		# Livestock Event.validate() finds the Service itself and settles the sire
		# there (common.sire), which covers this path and every other.
		if related_pregnancy:
			try:
				preg = frappe.get_doc("Livestock Event", related_pregnancy)
				if preg.event_type != "Service" and preg.related_service:
					related_pregnancy = preg.related_service
			except Exception:
				pass

		retro = d.get("retro") or None
		made = {}
		warnings = []
		if retro:
			made = retro_birth.record(dam_name, event_date, as_dict(retro), operator)
			related_pregnancy = made["service"]
		else:
			# FARM-TYPE: refused without a basis only where the birth window is
			# enforced (birth_window.enforced: beef / natural service); a dairy
			# farm records it as before, with a warning.
			related_pregnancy, warning = birth_window.settle(dam_name, event_date, related_pregnancy or None)
			related_pregnancy = related_pregnancy or ""
			if warning:
				warnings.append(warning)

		calving = frappe.new_doc("Livestock Event")
		calving.animal = dam_name
		calving.event_type = "Calving"
		calving.event_date = event_date
		calving.current_herd = dam.current_herd or ""
		calving.custom_calving_outcome = outcome
		calving.custom_no_of_calves = len(calves)
		# Livestock Event carries the field; set directly rather than through
		# backdate.stamp, which asks the meta a test double does not have.
		calving.custom_is_backdated = 1 if is_backdated else 0
		calving.operator = operator
		calving.remarks = remarks
		if related_pregnancy:
			calving.custom_related_pregnancy = related_pregnancy
		append_items(calving, d)
		calving.insert()
		calving.submit()

		# One calf-creation path: record_calf_births owns the per-calf loop and lets
		# the Livestock Event controller create each Animal. A second copy of this
		# loop here is what would make a form-booked birth create the calf twice.
		#
		# Gated on outcome, matching the before the reorg behaviour exactly: a Still
		# Birth creates only the Calving, with no Birth events at all. Abortion
		# used to reach this same gate as a custom_calving_outcome value; a later change
		# removed it from that Select entirely (pregnancy loss is now its own
		# Abortion event type — see LivestockEvent.close_pregnancy_after_abortion),
		# so calving.insert() above now rejects outcome="Abortion" itself, before
		# this gate is even reached.
		created = []
		if outcome == "Live Birth":
			births = record_calf_births(
				{
					"calving": calving.name,
					"calves": [_calf_row(c, outcome, numbers.get(i, "")) for i, c in enumerate(calves)],
				}
			)
			# Propagate, don't index blindly. record_calf_births answers with
			# {"error": ...} like every endpoint here, and reading ["created"]
			# off that turned any real failure into KeyError('created') — which
			# reached the operator as the word "created" and nothing else.
			if births.get("error"):
				frappe.throw(births["error"])
			created = births.get("created") or []

		return {
			"ok": True,
			"is_backdated": bool(is_backdated),
			"retro": made or None,
			"service": calving.custom_related_pregnancy or "",
			"service_created": bool(calving.flags.get("service_created") or made),
			# Everything this call made, by name, so a client can show it and undo it.
			"created": {
				"calving": calving.name,
				"births": [c.get("birth") for c in created if c.get("birth")],
				"animals": [c.get("animal") for c in created if c.get("animal")],
				"service": made.get("service") or (calving.flags.get("derived_docs") or {}).get("service"),
				"pregnancy_diagnosis": made.get("pregnancy_diagnosis")
				or (calving.flags.get("derived_docs") or {}).get("pregnancy_diagnosis"),
				"movements": made.get("movements") or [],
			},
			"warnings": warnings,
			"sire_animal": calving.get("sire_animal") or "",
			"name": calving.name,
			"outcome": outcome,
			"num_calves": len(calves),
			"calves": created,
		}

	return run(go, "livestock record_birth failed")
