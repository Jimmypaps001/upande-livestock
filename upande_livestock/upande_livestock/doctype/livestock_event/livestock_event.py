# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Livestock Event controller.

Ported from sandboxed Frappe Server Scripts into real DocType-event hooks:
  - before_insert : "Updates animal status, creates alerts, and updates related events" (Before Insert)
  - validate      : "VALIDATION FOR SERVICE EVENTS" then "herd_movement_processor" (Before Save)
  - on_submit     : "Update Service from Diagnosis" then "Livestock Auto Journal Entry" (After Submit)

The sandboxed scripts used `doc` for the current document; here that is `self`.
"""

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils import getdate, nowdate

from upande_livestock.serverscripts.common import backdate
from upande_livestock.serverscripts.common import beef_events, natural_service
from upande_livestock.serverscripts.common.beef_settings import default_service_type
from upande_livestock.serverscripts.common import event_items, event_types
from upande_livestock.serverscripts.common import stock as livestock_stock
from upande_livestock.serverscripts.common import cost_center as livestock_cost_center

from upande_livestock.serverscripts.common.animal import create_calf
from upande_livestock.serverscripts.common.guards import check_guards
from upande_livestock.serverscripts.common.notice import heading
from upande_livestock.serverscripts.common import livestock_sire as _LS
from upande_livestock.serverscripts.common.sire import sire_link_of, sire_of
from upande_livestock.serverscripts.common.sire import straw_of as sire_straw_of
from upande_livestock.serverscripts.common.timings import get_timing

# The headings the reminders this controller raises carry. An icon here because
# a ToDo in a list of forty is SCANNED; the refusals below are read, and get
# words. See serverscripts/common/notice.py.
CHECK_DUE = heading("search", "Pregnancy check due")
CALVING_SOON = heading("calendar", "Calving expected soon")
READY_TO_BREED = heading("repeat", "Ready for re-breeding")

#: What a service's pregnancy_confirmation_status becomes once its check comes
#: back. That one field is the service's outcome: it once had two shadows,
#: `service_status` and `custom_status_after_test`, written alongside it and
#: read by almost nothing, one of them in a spelling ("Successfull") its twin's
#: writer never used.
SERVICE_HELD = "Confirmed"
SERVICE_FAILED = ("Not Pregnant", "Aborted")


def warn_on_calving_mismatch(calving_name):
	"""Warn, never block, when a calving's expected and recorded birth counts
	disagree.

	A module-level function, not a method, so it has one caller-agnostic
	definition shared by both places that need it: LivestockEvent's own
	refresh_calving_birth_count (fired once per Birth submit/cancel outside a
	batch) and serverscripts.breeding.record_calf_births (fired once after its whole
	multi-calf loop finishes, not per calf — see refresh_calving_birth_count's
	docstring for why per-calf would produce false alarms on an in-progress,
	ultimately-correct batch). Reads both counts fresh from the database rather
	than trusting an in-memory doc, since the caller may hold either the
	Calving or a Birth event.
	"""
	if not calving_name:
		return
	row = frappe.db.get_value(
		"Livestock Event", calving_name, ["custom_no_of_calves", "births_recorded"]
	)
	if not row:
		# The calving this Birth points at is gone. `frappe.db.get_value` answers
		# None for a missing record, and unpacking that raised TypeError — from
		# `on_cancel`, so a Birth whose calving had been deleted could not even
		# be cancelled, and the failure named an unpacking error rather than the
		# missing document. A count against a calving nobody can read has no
		# answer, and warning about it helps nobody; say nothing.
		return
	expected, recorded = row
	expected = expected or 0
	recorded = recorded or 0
	if expected and recorded and expected != recorded:
		frappe.msgprint(
			_("This calving expects {0} calves but {1} Birth events are recorded.").format(
				expected, recorded
			),
			alert=True,
			indicator="orange",
		)


def _validate_pregnancy_link(doc):
	"""`custom_related_pregnancy` must name a Service event for this same animal.

	Every reader of this field joins it against a Service — breeding_lists'
	ready-for-service query, the overdue-pregnancy-check scheduler, the
	"not already calved" guard above, the Abortion auto-link, and the gestation
	check immediately below, which reads `service_date` off whatever it points
	at. A Pregnancy Diagnosis has no `service_date`, so pointing at one makes
	all of them fail *silently*: the joins match nothing, the gestation warning
	never fires, and a served cow's Service stays open forever, so she is never
	listed as ready to serve again.

	The auto-resolver above always picks a Service, but it only runs when the
	field is blank. record_calf_births() and create_abortion_event() set it
	straight from a client-supplied `related_pregnancy`, which is how 10 of the
	14 Calvings on the Kaitet site ended up pointing at a Diagnosis. Validating
	here covers every write path, including the desk form.

	A Diagnosis carries `related_service`, so the message names the event the
	caller almost certainly meant.
	"""
	linked = frappe.db.get_value(
		"Livestock Event",
		doc.custom_related_pregnancy,
		["event_type", "animal", "related_service"],
		as_dict=True,
	)
	if not linked:
		return  # a broken Link is the Link field's error to report, not ours

	if linked.event_type != "Service":
		hint = ""
		if linked.event_type == "Pregnancy Diagnosis" and linked.related_service:
			hint = _(" Did you mean {0}, the service it confirmed?").format(linked.related_service)
		frappe.throw(
			_("Related Pregnancy must be a Service event, but {0} is a {1} event.{2}").format(
				doc.custom_related_pregnancy, linked.event_type, hint
			)
		)

	if linked.animal != doc.animal:
		frappe.throw(
			_("Related Pregnancy {0} belongs to {1}, not {2}.").format(
				doc.custom_related_pregnancy, linked.animal, doc.animal
			)
		)


def open_pregnancy_as_of(animal, as_of):
	"""The confirmed pregnancy that is still open on `as_of`, or None.

	Open on a date means: its Service is dated on or before it, it had been
	confirmed by then, and no Calving linked to it (nor an Abortion, nor an
	Aborted diagnosis on its Service) is dated on or before it. Looking only at the animal's
	state today made history impossible to enter out of order: a Service from
	last January was refused because the animal calved last October.
	"""
	rows = frappe.db.sql(
		"""
		SELECT ae.name, ae.service_date, ae.expected_calving_date
		FROM `tabLivestock Event` ae
		WHERE ae.animal = %(animal)s
		AND ae.event_type = 'Service'
		AND ae.docstatus = 1
		AND ae.service_date <= %(d)s
		AND (ae.pregnancy_confirmation_date IS NULL OR ae.pregnancy_confirmation_date <= %(d)s)
		AND (
			ae.pregnancy_confirmation_status = 'Confirmed'
			OR (
				ae.pregnancy_confirmation_status = 'Aborted'
				AND EXISTS (
					SELECT 1 FROM `tabLivestock Event` x
					WHERE x.docstatus = 1 AND x.animal = ae.animal
					AND (
						(x.event_type = 'Abortion' AND x.custom_related_pregnancy = ae.name)
						OR (x.event_type = 'Pregnancy Diagnosis' AND x.related_service = ae.name
							AND x.diagnosis_result = 'Aborted')
					)
					AND x.event_date > %(d)s
				)
			)
		)
		AND NOT EXISTS (
			SELECT 1 FROM `tabLivestock Event` closer
			WHERE closer.animal = ae.animal
			AND closer.docstatus = 1
			AND closer.event_date <= %(d)s
			AND (
				(closer.event_type = 'Calving' AND closer.custom_related_pregnancy = ae.name)
				OR (closer.event_type = 'Abortion' AND closer.custom_related_pregnancy = ae.name)
				OR (closer.event_type = 'Pregnancy Diagnosis' AND closer.related_service = ae.name
					AND closer.diagnosis_result = 'Aborted')
			)
		)
		ORDER BY ae.service_date DESC
		LIMIT 1
		""",
		{"animal": animal, "d": as_of},
		as_dict=True,
	)
	return rows[0] if rows else None


_REPRO_EVENT_TYPES = ("Service", "Pregnancy Diagnosis", "Calving", "Abortion", "Heat Detection")
_REPRO_RANK = {"Calving": 0, "Abortion": 0, "Pregnancy Diagnosis": 1, "Heat Detection": 2, "Service": 3}


def recompute_repro_state(animal):
	"""Set the animal's breeding fields from her submitted history: the newest event wins.

	A backdated event submitted today must not overwrite the animal with the state of
	a day long past, so no event writes these fields directly any more than it must;
	each breeding event calls this on submit and on cancel. Events are replayed in
	date order (on one day: calving/abortion, then the check, then heat, then service).

	An animal with no breeding events is left as she is (a heifer stays a heifer). A
	cow marked Dry who is still pregnant stays Dry.
	"""
	if not animal or not frappe.db.exists("Animal", animal):
		return None
	events = frappe.db.sql(
		"""SELECT event_type, event_date, diagnosis_result, related_service, creation
		   FROM `tabLivestock Event` WHERE animal = %s AND docstatus = 1 AND event_type IN %s""",
		(animal, _REPRO_EVENT_TYPES),
		as_dict=True,
	)
	if not events:
		return None
	events.sort(key=lambda e: (str(e.event_date), _REPRO_RANK[e.event_type], e.creation))

	state = {"repro_status": "Open", "last_service_date": None, "expected_calving_date": None, "last_calving_date": None}
	for e in events:
		if e.event_type == "Service":
			state.update(repro_status="Served", last_service_date=e.event_date, expected_calving_date=None)
		elif e.event_type == "Pregnancy Diagnosis":
			if e.diagnosis_result == "Confirmed":
				svc = (
					frappe.db.get_value(
						"Livestock Event", e.related_service, ["expected_calving_date", "service_date"], as_dict=True
					)
					if e.related_service
					else None
				)
				expected = svc.expected_calving_date if svc else None
				if not expected and svc and svc.service_date:
					# Older Services were saved without it.
					expected = frappe.utils.add_days(svc.service_date, get_timing("gestation_period_days"))
				state.update(repro_status="Pregnant", expected_calving_date=expected)
			else:
				state.update(repro_status="Open", expected_calving_date=None)
		elif e.event_type == "Calving":
			state.update(repro_status="Open", last_calving_date=e.event_date, expected_calving_date=None)
		else:  # Abortion, Heat Detection
			state.update(repro_status="Open", expected_calving_date=None)

	if state["repro_status"] == "Pregnant" and frappe.db.get_value("Animal", animal, "repro_status") == "Dry":
		state["repro_status"] = "Dry"
	frappe.db.set_value("Animal", animal, state, update_modified=False)
	return state


def natural_service_default():
	"""Does this farm record natural service by default (Settings -> Default Service Type)?"""
	return default_service_type() == "Natural"


class LivestockEvent(Document):
	def autoname(self):
		"""Name as TYPE-YEAR-#####, e.g. FEEDING-2026-00001.

		The animal is a field on this document, so it has no business being in the
		name. The year comes from event_date rather than today, so a backdated entry
		files under the year it happened.
		"""
		if not self.event_type:
			frappe.throw(_("Event Type is required to name a Livestock Event"))

		prefix = re.sub(r"[^A-Z0-9]+", "-", self.event_type.upper()).strip("-")
		year = getdate(self.event_date or nowdate()).year
		self.name = make_autoname(f"{prefix}-{year}-.#####")

	def _type_creates_animal(self):
		if not self.event_type:
			return False
		return bool(frappe.db.get_value("Livestock Event Type", self.event_type, "creates_animal"))

	def move_dam_after_calving(self):
		"""Put the dam in the herd a fresh cow belongs to, as a real Movement.

		A Movement event and not a bare db.set_value, because the move IS the
		history: days_in_current_herd measures from the last Movement into a
		herd, and the dry period a cow gets in Steamers is decided by the herd
		she arrived from. A cow teleported by a field write has no arrival, so
		both of those questions get the wrong answer for the rest of her life.

		NOT DONE WHEN SHE HAS MOVED SINCE. Backdating a calving from six months
		ago must not drag a cow out of the herd she is standing in today — she
		may have been served, confirmed and dried off again since. The calving
		is still recorded; only the move is skipped, and the reason is said out
		loud rather than left as silence.
		"""
		from upande_livestock.serverscripts.common import herd_movement

		if not self.animal:
			return
		# FARM-TYPE: a dairy farm sends a fresh cow to its post-calving / high-yield
		# herd; a beef farm (no such herd set) to Livestock Settings' cow herd.
		destination = herd_movement.post_calving_herd() or herd_movement.cow_herd()
		if not destination:
			return
		current = frappe.db.get_value("Animal", self.animal, "current_herd")
		if current == destination:
			return

		if self._moved_since():
			frappe.msgprint(
				_("{0} has moved herds since {1}, so this calving leaves her where she is.").format(
					self.animal, frappe.utils.formatdate(self.event_date)),
				alert=True, indicator="orange")
			return

		self._post_movement(destination, current, _("Calved on {0} — {1}").format(
			frappe.utils.formatdate(self.event_date), self.name))

	def move_after_drying_off(self):
		"""Put a dried-off cow in the herd the drying off names, as a real Movement.

		The drying off recorded new_herd and nothing acted on it: only Movement
		events move animals, so the cow went on standing in the milking herd —
		fed as a milker, counted as one, and her dry period never started its
		clock. Same reasoning as move_dam_after_calving: the move is history, so
		it is a Movement event, not a field write.

		The Movement points back here through reference_doctype/reference_name,
		so cancelling the drying off can find it and cancel it too.

		Nothing to do when she already stands in the destination, and nothing
		done when she has moved since (a backdated drying off must not drag her
		out of where she stands today).
		"""
		if not self.animal or not self.new_herd:
			return
		current = frappe.db.get_value("Animal", self.animal, "current_herd")
		if current == self.new_herd:
			return
		if self._moved_since():
			frappe.msgprint(
				_("{0} has moved herds since {1}, so this drying off leaves her where she is.").format(
					self.animal, frappe.utils.formatdate(self.event_date)),
				alert=True, indicator="orange")
			return
		self._post_movement(self.new_herd, current, _("Dried off on {0} — {1}").format(
			frappe.utils.formatdate(self.event_date), self.name), link_back=True)

	def cancel_drying_off_movement(self):
		"""Cancel the Movement this drying off made; its own on_cancel puts her back."""
		if self.event_type != "Drying Off":
			return
		for name in frappe.get_all("Livestock Event", pluck="name", filters={
			"reference_doctype": "Livestock Event", "reference_name": self.name,
			"event_type": "Movement", "docstatus": 1,
		}):
			move = frappe.get_doc("Livestock Event", name)
			move.flags.ignore_permissions = True
			move.cancel()

	def _moved_since(self):
		return frappe.db.exists("Livestock Event", {
			"animal": self.animal,
			"event_type": "Movement",
			"docstatus": 1,
			"event_date": [">", self.event_date],
		})

	def _post_movement(self, destination, current, remarks, link_back=False):
		move = frappe.new_doc("Livestock Event")
		move.event_type = "Movement"
		move.animal = self.animal
		move.event_date = self.event_date
		move.new_herd = destination
		move.current_herd = current or ""
		move.operator = self.operator
		move.remarks = remarks
		if link_back:
			move.reference_doctype = "Livestock Event"
			move.reference_name = self.name
		if self.meta.has_field("custom_is_backdated"):
			move.custom_is_backdated = self.get("custom_is_backdated") or 0
		# This event's own plumbing, not a Movement the operator chose to record:
		# it follows this event's switch, so a farm with Movement off still
		# moves the cow.
		move.flags.ignore_event_enabled = True
		move.insert(ignore_permissions=True)
		move.submit()

	def _settle_sire_link(self):
		"""A Service names its bull through the Livestock Sire record.

		A straw that belongs to a Livestock Sire fills the sire; a typed sire that
		is a Livestock Sire's label or code is linked; a chosen sire fills the text
		(with its code) when none was typed. Free text that matches nothing stays.
		"""
		if not self.get("sire_link"):
			if (self.get("sire") or "").strip():
				self.sire_link = _LS.find(self.sire)
			if not self.get("sire_link"):
				self.sire_link = _LS.for_item(sire_straw_of(self))
		if self.get("sire_link") and not (self.get("sire") or "").strip():
			self.sire = _LS.label_of(self.sire_link)

	def _calf_sire_link(self):
		"""The Livestock Sire for this birth's calf, by the same order as _calf_sire."""
		if self.get("sire_link"):
			return self.sire_link
		if not self.get("related_calving"):
			return None
		calving = frappe.db.get_value(
			"Livestock Event", self.related_calving, ["sire_link", "custom_related_pregnancy"], as_dict=True
		)
		if not calving:
			return None
		if calving.sire_link:
			return calving.sire_link
		if calving.custom_related_pregnancy and frappe.db.exists(
			"Livestock Event", calving.custom_related_pregnancy
		):
			return sire_link_of(frappe.get_doc("Livestock Event", calving.custom_related_pregnancy))
		return None

	def _calf_sire(self):
		"""The bull behind this birth's calf, or "" when nobody can say.

		A sire typed on the Birth wins; then the Calving's own; then the bull
		behind the Service the Calving came from. Never invented.
		"""
		typed = (self.get("sire") or "").strip()
		if typed:
			return typed
		linked = _LS.label_of(self.get("sire_link"))
		if linked:
			return linked
		if not self.get("related_calving"):
			return ""
		calving = frappe.db.get_value(
			"Livestock Event", self.related_calving, ["sire", "custom_related_pregnancy"], as_dict=True
		)
		if not calving:
			return ""
		if (calving.sire or "").strip():
			return calving.sire.strip()
		if calving.custom_related_pregnancy and frappe.db.exists(
			"Livestock Event", calving.custom_related_pregnancy
		):
			return sire_of(frappe.get_doc("Livestock Event", calving.custom_related_pregnancy)) or ""
		return ""

	def _fill_linked_calf_sire(self):
		"""A Birth pointed at an existing calf (data import) fills a blank sire_name.

		Never overwrites one that is already there.
		"""
		if not self._type_creates_animal() or self.is_stillborn or not self.animal:
			return
		if frappe.db.get_value("Animal", self.animal, "sire_name"):
			return
		sire = self._calf_sire()
		if sire:
			frappe.db.set_value(
				"Animal", self.animal,
				{"sire_name": sire, "sire_link": self._calf_sire_link()}, update_modified=False,
			)

	def create_calf_if_needed(self):
		"""For a Birth event with no animal yet, create the calf and point at it.

		This is the one place a calf Animal is created. api/operations.py's
		record_birth and record_calf_births both build a Birth event with `animal`
		left unset and let this method create it, rather than creating the Animal
		themselves — a second calf-creation path is what would let a form-booked
		or API-booked birth create the calf twice.
		"""
		if not self._type_creates_animal():
			return
		if self.animal:
			return
		if self.is_stillborn:
			return
		if not self.dam:
			frappe.throw(_("Select the dam for a Birth event."))

		self.animal = create_calf(
			dam=self.dam,
			tag_number=self.calf_tag_number,
			sex=self.calf_sex,
			event_date=self.event_date,
			birth_weight=self.calf_birth_weight_kg,
			burn_name=self.calf_burn_name,
			# An empty/unset calf_herd must still fall back to resolve_calf_herd()
			# inside create_calf() — only a real herd name should override it, and
			# that fallback is now sex-aware.
			herd=self.calf_herd or None,
			breed=self.get("calf_breed") or None,
			health_status=self.get("calf_health_status") or None,
			vet_remarks=self.get("calf_vet_remarks") or None,
			photo=self.get("calf_photo") or None,
			sire=self._calf_sire() or None,
			sire_link=self._calf_sire_link(),
			# Beef: the farm's own bull behind the service (Animal link).
			sire_animal=self.get("sire_animal") or None,
		)

	def before_insert(self):
		had_calf = bool(self.animal)
		self.create_calf_if_needed()
		if had_calf:
			self._fill_linked_calf_sire()
			if self._type_creates_animal() and not self.is_stillborn:
				from upande_livestock.serverscripts.common.calf_asset import create_calf_asset

				create_calf_asset(self.animal)

		# A stillborn Birth event has no calf to point at, so there is no Animal to
		# update. Everything below this line is per-animal status maintenance.
		if not self.animal:
			return

		# ============================================================
		# UPDATE ANIMAL STATUS ON ASSET
		# ============================================================

		animal = frappe.get_doc("Animal", self.animal)

		if self.event_type == "Service":
			# Update reproductive status on Asset
			if animal.meta.has_field("repro_status"):
				animal.db_set("repro_status", "Served", update_modified=False)
			if animal.meta.has_field("last_service_date"):
				animal.db_set("last_service_date", self.service_date, update_modified=False)
			if animal.meta.has_field("custom_pregnancy_status"):
				animal.db_set("custom_pregnancy_status", "Pending Check", update_modified=False)

			# Create pregnancy check alert/reminder
			if self.pregnancy_check_due_date:
				existing_todo = frappe.db.exists(
					{
						"doctype": "ToDo",
						"reference_type": "Livestock Event",
						"reference_name": self.name,
						"status": ["!=", "Cancelled"],
					}
				)

				# No "check due" reminder on a farm that does not diagnose.
				if not existing_todo and event_types.is_enabled("Pregnancy Diagnosis"):
					todo = frappe.get_doc(
						{
							"doctype": "ToDo",
							"description": f"""{CHECK_DUE}<br>
                            Animal: {self.animal}<br>
                            Service Date: {frappe.utils.formatdate(self.service_date)}<br>
                            Check Due: {frappe.utils.formatdate(self.pregnancy_check_due_date)}<br>
                            Event: {self.name}""",
							"reference_type": "Livestock Event",
							"reference_name": self.name,
							"assigned_by": frappe.session.user,
							"priority": "Medium",
							"date": self.pregnancy_check_due_date,
							"status": "Open",
						}
					)

					# Assign to operator if exists
					if self.operator:
						operator_user = frappe.db.get_value("Employee", self.operator, "user_id")
						if operator_user:
							todo.allocated_to = operator_user

					todo.insert(ignore_permissions=True)
					pass


		if self.event_type == "Calving":
			# Update animal status
			if animal.meta.has_field("repro_status"):
				animal.db_set("repro_status", "Open", update_modified=False)
			if animal.meta.has_field("custom_pregnancy_status"):
				animal.db_set("custom_pregnancy_status", "Not Pregnant", update_modified=False)
			if animal.meta.has_field("last_calving_date"):
				animal.db_set("last_calving_date", self.event_date, update_modified=False)

			# Increment lactation number
			if animal.meta.has_field("parity"):
				current_lactation = animal.parity or 0
				animal.db_set("parity", current_lactation + 1, update_modified=False)

			# Create re-breeding alert
			if self.meta.has_field("ready_for_service_date") and self.ready_for_service_date:
				existing_rebreeding_todo = frappe.db.exists(
					{
						"doctype": "ToDo",
						"reference_type": "Livestock Event",
						"reference_name": self.name,
						"description": ["like", "%Ready for Re-breeding%"],
						"status": ["!=", "Cancelled"],
					}
				)

				if not existing_rebreeding_todo and event_types.is_enabled("Service"):
					todo = frappe.get_doc(
						{
							"doctype": "ToDo",
							"description": f"""{READY_TO_BREED}<br>
                            Animal: {self.animal}<br>
                            Calved: {frappe.utils.formatdate(self.event_date)}<br>
                            Ready from: {frappe.utils.formatdate(self.ready_for_service_date)}<br><br>
                            <i>Animal has completed voluntary waiting period.</i>""",
							"reference_type": "Livestock Event",
							"reference_name": self.name,
							"priority": "Medium",
							"date": self.ready_for_service_date,
							"status": "Open",
						}
					)
					todo.insert(ignore_permissions=True)
					pass

		# Movement herd update + herd-count recompute are handled solely by the
		# herd_movement_processor script. Doing it here (Before Insert) would pre-empt
		# that script and suppress its number_of_animals recompute, so it is omitted.

		# Commit all changes
		pass

	def one_date(self):
		"""`event_date` is the date. A Service's `service_date` and a Pregnancy
		Diagnosis's `diagnosis_date` are copies of it, kept for the queries that
		read them.

		They were separate fields, both on the form, and nothing kept them in
		step: a date corrected in one left the other where it was, and
		align_event_date_with_type_date had to repair rows after the fact. A
		caller that still sends only the type date has it taken as the date.
		"""
		twin = {"Service": "service_date", "Pregnancy Diagnosis": "diagnosis_date"}.get(self.event_type)
		if not twin:
			return
		if not self.event_date and self.get(twin):
			self.event_date = self.get(twin)
		self.set(twin, self.event_date)

	def validate(self):
		# ============================================================
		# AN EVENT THE FARM SWITCHED OFF
		# ============================================================
		# The menus hide it, but a stale phone or a hand-made request does not
		# read menus. Only a NEW record is refused: one already on file can still
		# be corrected, submitted or cancelled after the switch. Internal
		# history-only writes (the retro birth path's movement) set the flag:
		# they are plumbing for another event, not a record of this one.
		if self.is_new() and not self.flags.ignore_event_enabled:
			event_types.assert_enabled(self.event_type)

		# ============================================================
		# THE DATE, BEFORE ANYTHING TRUSTS IT
		# ============================================================
		# custom_is_backdated is read_only, which is a desk affordance and nothing
		# more: a client with create rights can POST it set to 1 alongside today's
		# event_date over REST and collect both things the flag buys — the guard
		# exemption at guards.check_guards() and the drug/semen stock suppression in
		# post_stock_issue() below, which does not consult the backdating window at
		# all. Clear a claim the date does not support. The flag is still STORED,
		# never derived: this only unsets one that is false.
		self.one_date()
		backdate.assert_not_future(self.event_date, _("Event Date"))
		backdate.sanitise(self, "event_date")

		# ============================================================
		# CONDITIONAL MANDATORY: OPERATOR
		# ============================================================
		# operator carries mandatory_depends_on: "eval:!doc.reference_doctype"
		# in the DocType JSON (for the desk form's dynamic asterisk), but
		# Frappe's core Document._validate_mandatory() only ever checks
		# static reqd == 1 DocFields — mandatory_depends_on is a client-side
		# (desk UI) concept only and is never evaluated by server-side
		# insert()/submit(), including via the REST API, bench console, data
		# import or any other non-desk path. Without this explicit check, a
		# hand-entered event (no reference_doctype) could be created with no
		# operator through any of those paths, silently reintroducing the
		# exact class of gap this field was hardened against.
		if not self.reference_doctype and not self.operator:
			frappe.throw(
				_("{0} is mandatory for a hand-entered Livestock Event.").format(_("Operator(technician)")),
				frappe.MandatoryError,
			)

		# ============================================================
		# CONDITIONAL MANDATORY: ANIMAL
		# ============================================================
		# animal carries mandatory_depends_on: "eval:!doc.is_stillborn" in the
		# DocType JSON (for the desk form's dynamic asterisk), but — same as
		# operator above — mandatory_depends_on is a client-side (desk UI)
		# concept only and is never evaluated by server-side insert()/submit(),
		# including via the REST API, bench console, data import or any other
		# non-desk path. Without this explicit check, any event of any type
		# could be created with no animal through those paths.
		#
		# The only legitimate animal-less event is a stillborn Birth, so the
		# exemption is deliberately scoped to "this type creates animals AND
		# is_stillborn is set" rather than a bare "is_stillborn" check —
		# is_stillborn is only meaningful for Birth, and a bare check would let
		# a stillborn-flagged Feeding or Movement through animal-less too.
		#
		# create_calf_if_needed() runs in before_insert(), which the Frappe
		# insert() lifecycle runs before validate() — so for a non-stillborn
		# Birth, self.animal is already populated with the newly created calf
		# by the time this check runs.
		# A Feeding is the second legitimate animal-less event, and for a different
		# reason: feed is issued to a whole herd, not to one animal. Recording it per
		# animal would mean 119 identical rows for a single trough. The exemption is
		# scoped to "Feeding AND a herd is named" so it cannot become a way to save
		# an event with neither an animal nor a herd attached to anything.
		herd_level_feeding = self.event_type == "Feeding" and bool(self.current_herd)
		if (
			not self.animal
			and not (self._type_creates_animal() and self.is_stillborn)
			and not herd_level_feeding
		):
			frappe.throw(
				_("{0} is mandatory for this Livestock Event.").format(_("Animal")),
				frappe.MandatoryError,
			)

		# ============================================================
		# CONDITIONAL MANDATORY: CALF TAG / CALF SEX
		# ============================================================
		# calf_tag_number / calf_sex carry mandatory_depends_on, which Frappe
		# enforces only in the browser. A Birth event reaching us from the REST
		# API, data import or the mobile client would otherwise be accepted with
		# neither field set.
		if self._type_creates_animal() and not self.is_stillborn:
			# Sex first: it decides the letter the number is issued under, so a
			# missing sex has to be refused before anything is allocated.
			if self.calf_sex not in ("Female", "Male"):
				frappe.throw(
					_("Calf Sex must be Female or Male for a Birth event."),
					frappe.MandatoryError,
				)
			if not self.calf_tag_number:
				# Filled in, not refused. Refusing a blank was right when a person
				# typed the number; now the system issues it, and a blank means
				# "nobody has issued one yet" — this method's job to settle.
				#
				# Where it comes from depends on whether the calf exists. When
				# `animal` is already set the calf is already in the register and
				# its number IS its name; allocating a second one would record a
				# number belonging to nobody on the event that created it.
				if self.animal:
					self.calf_tag_number = self.animal
				else:
					from upande_livestock.serverscripts.common import animal_id

					self.calf_tag_number = animal_id.allocate(self.calf_sex, self.event_date)

		# ============================================================
		# CONDITIONAL MANDATORY: ABORTION CAUSE
		# ============================================================
		# abortion_cause carries mandatory_depends_on, which Frappe enforces only
		# in the browser (same gap as operator/animal/calf_tag_number/calf_sex
		# above). Without this, an Abortion event reaching us from the REST API,
		# data import or the mobile client could be recorded with no cause at all.
		if self.event_type == "Abortion" and not self.abortion_cause:
			frappe.throw(
				_("{0} is mandatory for an Abortion event.").format(_("Probable Cause")),
				frappe.MandatoryError,
			)

		# ============================================================
		# RELATED PREGNANCY MUST BE A SERVICE
		# ============================================================
		# Both event types that carry this field are checked in one place. The
		# auto-resolvers further down only run when it is blank and always pick
		# a Service for this animal, so this covers exactly the case they miss:
		# a value supplied by a caller.
		if self.custom_related_pregnancy and self.event_type in ("Calving", "Abortion"):
			_validate_pregnancy_link(self)

		# ============================================================
		# CLEAR-DETECTION: EVENT DATE (reject blanking a stored date)
		# ============================================================
		# event_date has no reqd/mandatory_depends_on in the DocType JSON at
		# all, but it does carry `"default": "Today"` — and
		# Document.insert() always calls _set_defaults() before validate()
		# ever runs, on every path. That means a brand-new document can
		# never actually reach this method with a blank event_date:
		# verified directly against this site — frappe.get_doc({...}) with
		# no event_date, frappe.get_doc({..., "event_date": None}),
		# doc.event_date = None set before insert(), and a
		# frappe.client.insert REST call with event_date: None were all
		# silently repopulated to today before validate() saw them. A
		# previous version of this block special-cased self.is_new() to
		# require event_date on new documents; that branch could never
		# fire and was dead code.
		#
		# The real gap is on UPDATE: the field default only reapplies while
		# a document is still new, so once a row exists, setting
		# event_date = None and calling save() persists the NULL —
		# verified the same way. That is exactly how the 5 NULL rows on
		# kaitet.local were produced: two of the three duplicate
		# Client-Script-era `frappe.ui.form.on("Livestock Event", ...)`
		# registrations in public/js/livestock_event.js unconditionally did
		# `frm.set_value("event_date", null)` on a later desk save. That JS
		# bug is fixed alongside this check, but the REST API, data import
		# and the mobile client never went through that JS at all, so a
		# structural, server-side guard on the update path is what actually
		# closes the gap.
		#
		# This matters beyond the missing date: livestock_guards.py's age
		# and interval rules return early whenever event_date is falsy, so
		# an event with no date silently escapes every guard this project
		# built.
		#
		# Reject only the transition that actually causes damage: a stored
		# date being cleared. self.get_doc_before_save() holds exactly the
		# pre-update row here — check_if_latest() (called from both
		# insert() and _save(), before run_before_save_methods() ever calls
		# validate()) always populates it ahead of validate() whenever this
		# is not a new document, and is None for a new/nonexistent
		# document, so this skips cleanly on insert with no separate
		# is_new() check needed. A row that is already NULL (the 3
		# remaining Calving rows with no recoverable date) is not being
		# cleared by this save, so nothing here blocks it from being
		# resaved.
		stored = self.get_doc_before_save()
		if stored and stored.event_date and not self.event_date:
			frappe.throw(
				_("{0} is mandatory for a Livestock Event.").format(_("Event Date")),
				frappe.MandatoryError,
			)

		# ============================================================
		# VALIDATION FOR SERVICE EVENTS
		# ============================================================

		if self.event_type == "Service":
			self._settle_sire_link()

			# Rule 1: No second service without feedback on first service.
			# AS OF THIS SERVICE'S DATE: only a Service dated on or before it can be the
			# one still waiting for an answer. A Service dated later is history that
			# happened after this one and has no say.
			pending_services = frappe.db.sql(
				"""
                SELECT name, service_date, pregnancy_confirmation_status
                FROM `tabLivestock Event`
                WHERE animal = %s
                AND event_type = 'Service'
                AND docstatus = 1
                AND pregnancy_confirmation_status = 'Pending'
                AND service_date <= %s
                AND name != %s
                ORDER BY service_date DESC
                LIMIT 1
            """,
				(self.animal, self.service_date, self.name or "new"),
				as_dict=True,
			)

			if pending_services:
				last_service = pending_services[0]
				days_since = frappe.utils.date_diff(self.service_date, last_service.service_date)

				frappe.throw(f"""<b>Cannot record a new service</b><br><br>
                    This animal has a pending service from <b>{frappe.utils.formatdate(last_service.service_date)}</b> ({days_since} days ago).<br>
                    <b>Action Required:</b> Complete pregnancy diagnosis for service <b>{last_service.name}</b> first.<br><br>
                    <i>Tip: Go to Livestock Events → Find service → Record pregnancy diagnosis</i>""")

			# Rule 2: Check if animal is already confirmed pregnant, as of this date.
			active_pregnancy = open_pregnancy_as_of(self.animal, self.service_date)

			if active_pregnancy:
				pregnancy = active_pregnancy
				expected_calving = pregnancy.get("expected_calving_date")
				days_until = (
					frappe.utils.date_diff(expected_calving, frappe.utils.nowdate())
					if expected_calving
					else 0
				)

				frappe.throw(f"""<b>She is already pregnant</b><br><br>
                    Service Date: <b>{frappe.utils.formatdate(pregnancy.service_date)}</b><br>
                    Expected Calving: <b>{frappe.utils.formatdate(expected_calving) if expected_calving else 'Not set'}</b><br>
                    Days Until Calving: <b>{days_until}</b> days<br><br>
                    <b>Action:</b> Cannot service pregnant animals. Wait for calving.""")

			# Rule 3: Check post-partum waiting period
			last_calving = frappe.db.sql(
				"""
                SELECT name, event_date, custom_calving_outcome
                FROM `tabLivestock Event`
                WHERE animal = %s
                AND event_type = 'Calving'
                AND docstatus = 1
                AND event_date <= %s
                ORDER BY event_date DESC
                LIMIT 1
            """,
				(self.animal, self.service_date),
				as_dict=True,
			)

			if last_calving:
				calving = last_calving[0]
				days_since_calving = frappe.utils.date_diff(self.service_date, calving.event_date)
				minimum_days = get_timing("post_calving_min_service_days")
				optimal_days = get_timing("post_calving_optimal_service_days")

				if days_since_calving < minimum_days:
					frappe.throw(f"""<b>Too early to serve her</b><br><br>
                        Last Calving: <b>{frappe.utils.formatdate(calving.event_date)}</b> ({days_since_calving} days ago)<br>
                        Minimum Waiting Period: <b>{minimum_days} days</b><br>
                        Shortfall: <b>{minimum_days - days_since_calving} days</b><br><br>
                        <b>Reason:</b> Animal needs time for uterine involution and recovery.<br>
                        <b>Recommendation:</b> Wait at least {minimum_days} days post-calving.""")
				elif days_since_calving < optimal_days:
					frappe.msgprint(
						f"""<b>Early service</b><br><br>
                        Days since calving: <b>{days_since_calving}</b><br>
                        Optimal waiting period: <b>{optimal_days} days</b><br><br>
                        <i>Note: Service is allowed but conception rates improve after {optimal_days} days.</i>""",
						alert=True,
						indicator="orange",
					)

			# Rule 4: post-abortion waiting period (0 disables it)
			abortion_wait = get_timing("post_abortion_min_service_days")
			if abortion_wait:
				last_abortion = frappe.db.sql(
					"""SELECT name, event_date FROM `tabLivestock Event`
					   WHERE animal = %s AND event_type = 'Abortion' AND docstatus = 1
					   AND event_date <= %s
					   ORDER BY event_date DESC LIMIT 1""",
					(self.animal, self.service_date),
					as_dict=True,
				)
				if last_abortion:
					days_since = frappe.utils.date_diff(self.service_date, last_abortion[0].event_date)
					if days_since < abortion_wait:
						frappe.throw(
							_(
								"Too early for service. Last abortion was {0} ({1} days ago); "
								"this farm requires {2} days. Adjust "
								"Livestock Settings → Minimum Days to Service After Abortion to change this."
							).format(
								frappe.utils.formatdate(last_abortion[0].event_date),
								days_since,
								abortion_wait,
							)
						)

			# Set initial pregnancy status
			if not self.pregnancy_confirmation_status:
				self.pregnancy_confirmation_status = "Pending"

			# The Select starts blank so other event types stop reading "A.I.";
			# a Service booked without one keeps the default it always had.
			beef_events.settle_service_type(self)
			beef_events.settle_service_sire(self)

		# ============================================================
		# VALIDATION FOR PREGNANCY DIAGNOSIS
		# ============================================================

		if self.event_type == "Pregnancy Diagnosis":
			# Must have related service
			if not self.related_service:
				# Try to auto-find most recent pending service
				recent_service = frappe.db.sql(
					"""
                    SELECT name, service_date
                    FROM `tabLivestock Event`
                    WHERE animal = %s
                    AND event_type = 'Service'
                    AND docstatus = 1
                    AND pregnancy_confirmation_status = 'Pending'
                    ORDER BY service_date DESC
                    LIMIT 1
                """,
					(self.animal,),
					as_dict=True,
				)

				if recent_service:
					self.related_service = recent_service[0].name
					frappe.msgprint(
						f"""Auto-linked to most recent service: <b>{recent_service[0].name}</b> from {frappe.utils.formatdate(recent_service[0].service_date)}""",
						alert=True,
						indicator="blue",
					)
				else:
					frappe.throw("""<b>No service to diagnose</b><br><br>
                        This animal has no pending service to diagnose.<br><br>
                        <b>Action Required:</b><br>
                        1. Ensure a service event has been recorded<br>
                        2. Service must be submitted (not draft)<br>
                        3. Service must have 'Pending' pregnancy status<br><br>
                        <i>Tip: Record the service event first, then come back to record diagnosis.</i>""")

			# Validate timing
			service = frappe.get_doc("Livestock Event", self.related_service)

			if not service.service_date:
				frappe.throw(f"""Related service {self.related_service} has no service date!""")

			if frappe.utils.getdate(self.diagnosis_date) < frappe.utils.getdate(service.service_date):
				frappe.throw(f"""<b>That diagnosis date cannot be right</b><br><br>
                    Diagnosis Date: <b>{frappe.utils.formatdate(self.diagnosis_date)}</b><br>
                    Service Date: <b>{frappe.utils.formatdate(service.service_date)}</b><br><br>
                    Diagnosis cannot be before service date!""")

			days_since_service = frappe.utils.date_diff(self.diagnosis_date, service.service_date)

			# Check timing appropriateness
			if days_since_service < get_timing("diagnosis_earliest_days"):
				frappe.msgprint(
					f"""<b>Very early diagnosis</b><br><br>
                    Days since service: <b>{days_since_service}</b><br>
                    Recommended minimum: <b>{get_timing("diagnosis_earliest_days")} days</b><br><br>
                    <i>Note: Pregnancy detection accuracy is lower before 21 days.</i>""",
					alert=True,
					indicator="orange",
				)
			elif days_since_service > get_timing("diagnosis_latest_days"):
				frappe.msgprint(
					f"""<b>Very late diagnosis</b><br><br>
                    Days since service: <b>{days_since_service}</b><br>
                    Recommended maximum: <b>{get_timing("diagnosis_latest_days")} days</b><br><br>
                    <i>Note: This diagnosis is overdue.</i>""",
					alert=True,
					indicator="red",
				)

			# Validate diagnosis result
			if not self.diagnosis_result:
				frappe.throw("Please select a diagnosis result: Confirmed, Not Pregnant, or Aborted")

		# ============================================================
		# VALIDATION FOR CALVING
		# ============================================================

		if self.event_type == "Calving":
			# Must link to pregnancy
			if not self.custom_related_pregnancy:
				# Try to auto-find confirmed pregnancy
				pregnancy = frappe.db.sql(
					"""
                    SELECT name, service_date, expected_calving_date
                    FROM `tabLivestock Event`
                    WHERE animal = %s
                    AND event_type = 'Service'
                    AND pregnancy_confirmation_status = 'Confirmed'
                    AND docstatus = 1
                    AND NOT EXISTS (
                        SELECT 1 FROM `tabLivestock Event` c
                        WHERE c.custom_related_pregnancy = `tabLivestock Event`.name
                        AND c.event_type = 'Calving'
                        AND c.docstatus = 1
                    )
                    ORDER BY service_date DESC
                    LIMIT 1
                """,
					(self.animal,),
					as_dict=True,
				)

				if pregnancy:
					self.custom_related_pregnancy = pregnancy[0].name
					frappe.msgprint(
						f"""Auto-linked to pregnancy from service: <b>{pregnancy[0].name}</b>""",
						alert=True,
						indicator="blue",
					)
				elif natural_service_default():
					# Natural service is recorded when it is perceived; a calving
					# is one of the three places it is perceived. Conception is the
					# calving date minus gestation (common/natural_service).
					self.custom_related_pregnancy = natural_service.ensure_pregnancy_for_calving(self)
					self.flags.service_created = True
				else:
					frappe.throw("""<b>No active pregnancy to calve from</b><br><br>
                        This animal has no confirmed pregnancy to calve from.<br><br>
                        <b>Action Required:</b><br>
                        1. Ensure a service has been recorded<br>
                        2. Pregnancy must be confirmed via diagnosis<br>
                        3. No previous calving recorded for this pregnancy<br><br>
                        <i>Tip: Complete the pregnancy confirmation first.</i>""")

			# Validate gestation length
			service = frappe.get_doc("Livestock Event", self.custom_related_pregnancy)

			# The calf's sire is the bull behind this Service. Settled HERE, where
			# the Service is known, because the app never sends related_pregnancy:
			# a caller that read the sire before this point saw a blank and stamped
			# it. A sire somebody typed stays.
			if not (self.sire or "").strip():
				self.sire = sire_of(service)
			if not self.get("sire_link"):
				self.sire_link = (
					_LS.find(self.sire) if (self.sire or "").strip() else None
				) or sire_link_of(service)
			if service.get("sire_animal") and not self.get("sire_animal"):
				self.sire_animal = service.sire_animal

			if service.service_date:
				gestation_days = frappe.utils.date_diff(self.event_date, service.service_date)

				if gestation_days < get_timing("gestation_short_warning_days"):
					frappe.msgprint(
						f"""<b>Short gestation</b><br><br>
                        Gestation Length: <b>{gestation_days} days</b><br>
                        Normal Range: <b>270-290 days</b><br><br>
                        <i>Note: This may indicate premature birth or abortion.</i>""",
						alert=True,
						indicator="orange",
					)
				elif gestation_days > get_timing("gestation_long_warning_days"):
					frappe.msgprint(
						f"""<b>Long gestation</b><br><br>
                        Gestation Length: <b>{gestation_days} days</b><br>
                        Normal Range: <b>270-290 days</b><br><br>
                        <i>Note: Verify the dates are correct.</i>""",
						alert=True,
						indicator="orange",
					)

			# Validate calving outcome
			if not self.custom_calving_outcome:
				frappe.throw("Please select the calving outcome: Live Birth, Still Birth, or Abortion")

		# ============================================================
		# VALIDATION FOR ABORTION
		# ============================================================
		# Auto-link mirrors the Calving block above (same query shape: most
		# recent Confirmed Service with no Calving recorded against it), with
		# one deliberate difference: Calving THROWS when nothing resolves,
		# Abortion does not.
		#
		# Why the asymmetry is correct: a Calving's own math (parity,
		# gestation length) is meaningless without a real pregnancy behind it.
		# An Abortion's own math (gestation_days_at_loss, in
		# compute_abortion_dates()) is already optional — guarded by
		# `if self.custom_related_pregnancy` — so there is nothing that
		# breaks by proceeding unlinked.
		#
		# Why throwing here would not even close the deadlock this auto-link
		# exists to fix: this query is the mirror image of Service Rule 2's
		# own query (a Confirmed pregnancy with no linked Calving). If this
		# query finds nothing, there is, by construction, no such row for
		# Rule 2 to ever throw on for this animal — so refusing to save the
		# Abortion would protect nothing, while blocking a real loss from
		# ever being recorded for a cow whose confirmation paperwork (a
		# Pregnancy Diagnosis event) was never entered. That may be
		# legitimate data this app must not refuse.
		if self.event_type == "Abortion" and not self.custom_related_pregnancy:
			pregnancy = frappe.db.sql(
				"""
                SELECT name, service_date
                FROM `tabLivestock Event`
                WHERE animal = %s
                AND event_type = 'Service'
                AND pregnancy_confirmation_status = 'Confirmed'
                AND docstatus = 1
                AND NOT EXISTS (
                    SELECT 1 FROM `tabLivestock Event` c
                    WHERE c.custom_related_pregnancy = `tabLivestock Event`.name
                    AND c.event_type = 'Calving'
                    AND c.docstatus = 1
                )
                ORDER BY service_date DESC
                LIMIT 1
            """,
				(self.animal,),
				as_dict=True,
			)

			if pregnancy:
				self.custom_related_pregnancy = pregnancy[0].name
				frappe.msgprint(
					f"""Auto-linked to pregnancy from service: <b>{pregnancy[0].name}</b>""",
					alert=True,
					indicator="blue",
				)
			else:
				frappe.msgprint(
					_(
						"No confirmed pregnancy found to link this Abortion to. Recording "
						"without a linked pregnancy — gestation length at loss will not be "
						"calculated."
					),
					alert=True,
					indicator="orange",
				)

		# ============================================================
		# VALIDATION FOR MOVEMENT
		# ============================================================

		if self.event_type == "Drying Off" and not self.new_herd and self.docstatus == 0:
			# Every path lands her somewhere: the endpoint fills this from the
			# setting, and a desk form left blank gets the same answer.
			from upande_livestock.serverscripts.common import herd_movement

			self.new_herd = herd_movement.dry_off_destination()["herd"]

		if self.event_type == "Movement":
			# Only while the document is new. validate() runs twice — once at
			# insert, once at submit — and the herd movement processor further
			# down this same method has already written the new herd onto the
			# Animal by the time the second pass arrives. Re-reading it there
			# makes current_herd equal new_herd and trips the guard below, so an
			# animal that had NO herd could never be moved into one: the insert
			# succeeded and the submit threw "cannot be the same".
			# A history-only move (a birth's retro path, common/retro_birth) names
			# the herd she LEFT on that day from her herd history, not from where
			# she stands today, and may honestly name none.
			if not self.current_herd and self.is_new() and not self.flags.history_only:
				animal_herd = frappe.db.get_value("Animal", self.animal, "current_herd")
				if animal_herd:
					self.current_herd = animal_herd

			if not self.new_herd:
				frappe.throw("Please select the destination herd")

			if self.current_herd == self.new_herd:
				frappe.throw("Current herd and new herd cannot be the same!")

			beef_events.check_movement(self)

		# ============================================================
		# CALCULATE DATES FOR ALL EVENTS
		# ============================================================

		if self.event_type == "Service" and self.service_date:
			# Calculate expected calving date
			self.expected_calving_date = frappe.utils.add_days(
				self.service_date, get_timing("gestation_period_days")
			)

			# Calculate pregnancy check due date
			self.pregnancy_check_due_date = frappe.utils.add_days(
				self.service_date, get_timing("pregnancy_check_days_after_service")
			)

			# Calculate next expected heat if fails
			self.next_expected_heat = frappe.utils.add_days(self.service_date, get_timing("heat_cycle_days"))

		if self.event_type == "Calving" and self.event_date:
			# Calculate when ready for re-breeding
			self.ready_for_service_date = frappe.utils.add_days(
				self.event_date, get_timing("post_calving_optimal_service_days")
			)

		# ============================================================
		# HERD MOVEMENT PROCESSOR
		# ============================================================

		# A history-only move corrects where she WAS (common/retro_birth): it is
		# a Movement so her herd history reads it, but she is not moved today.
		if self.event_type == "Movement" and self.animal and self.new_herd and not self.flags.history_only:
			try:
				# Get the previous herd BEFORE updating
				previous_herd = frappe.db.get_value("Animal", self.animal, "current_herd")

				# Only proceed if there's an actual herd change
				if previous_herd != self.new_herd:
					# Update the animal's current herd
					frappe.db.set_value("Animal", self.animal, "current_herd", self.new_herd)

					# Both counts through the one helper, which excludes retired
					# animals. Counting every row that points at the herd is what
					# left sold cows in the headcount and fed them.
					from upande_livestock.serverscripts.common.animal import recompute_herd_count

					if previous_herd:
						recompute_herd_count(previous_herd)
					recompute_herd_count(self.new_herd)

					frappe.msgprint(
						f"Animal {self.animal} successfully moved from {previous_herd or 'no herd'} to {self.new_herd}"
					)
				else:
					frappe.msgprint("No herd change detected")

			except Exception as e:
				frappe.log_error(message=str(e), title="Herd Movement Error")
				frappe.throw(f"Error: Could not update animal herd - {str(e)}")

		# ============================================================
		# AGE AND INTERVAL GUARDS
		# ============================================================
		# Not folded into the per-type blocks above: these seven rules apply
		# uniformly across event types (age at Service/Calving; interval at
		# Calving/Vaccination/Deworming/Hoof Trimming/Weight Recording) and are
		# the one piece of validation that must also bind for the REST API,
		# api/operations.record_birth, data import and the mobile client, not
		# just the desk form the rest of this method was ported from.
		self.compute_abortion_dates()
		check_guards(self)

	def compute_abortion_dates(self):
		"""Gestation length at loss, and when the dam may be served again."""
		if self.event_type != "Abortion":
			return

		if self.custom_related_pregnancy:
			service_date = frappe.db.get_value(
				"Livestock Event", self.custom_related_pregnancy, "service_date"
			)
			if service_date:
				self.gestation_days_at_loss = frappe.utils.date_diff(self.event_date, service_date)

		wait_days = get_timing("post_abortion_min_service_days")
		if wait_days:
			self.ready_for_service_date = frappe.utils.add_days(self.event_date, wait_days)

	def close_pregnancy_after_abortion(self):
		"""Reopen the dam and fail the lost service. Parity is NOT incremented."""
		if self.event_type != "Abortion":
			return

		animal = frappe.get_doc("Animal", self.animal)
		if animal.meta.has_field("repro_status"):
			animal.db_set("repro_status", "Open", update_modified=False)
		if animal.meta.has_field("custom_pregnancy_status"):
			animal.db_set("custom_pregnancy_status", "Not Pregnant", update_modified=False)
		if animal.meta.has_field("expected_calving_date"):
			animal.db_set("expected_calving_date", None, update_modified=False)

		if not self.custom_related_pregnancy:
			return

		service = frappe.get_doc("Livestock Event", self.custom_related_pregnancy)
		service.db_set("pregnancy_confirmation_status", "Aborted", update_modified=False)
		service.add_comment("Info", text=f"Pregnancy lost — recorded by Abortion event {self.name}")

	def settle_related_service(self):
		"""Write a pregnancy check back onto the service that asked for it.

		THIS RAN IN before_insert AND THEREFORE NEVER RAN AT ALL. The service a
		diagnosis answers is auto-linked in validate() when the caller did not name
		one — and validate runs AFTER before_insert, so `related_service` was still
		empty when this block asked for it and the whole thing was skipped. On this
		site that is thirty-four confirmed diagnoses and not one service marked
		Confirmed, which is why the farm reads as having no pregnant cows at all:
		`carrying_animals()` keys off the SERVICE, and so do the dry-off list, the
		calving list and the whole feed forecast.

		ON SUBMIT, NOT ON INSERT, for a second reason: a draft diagnosis is
		somebody still typing, and a draft must not turn a cow pregnant. It also
		means `self.name` exists, so the comment left on the service names the
		diagnosis instead of saying None.
		"""
		if self.event_type != "Pregnancy Diagnosis" or not self.related_service:
			return
		animal = frappe.get_doc("Animal", self.animal)
		service = frappe.get_doc("Livestock Event", self.related_service)

		if self.diagnosis_result == "Confirmed":
			service.db_set("pregnancy_confirmation_status", SERVICE_HELD, update_modified=False)
			service.db_set("pregnancy_confirmation_date", self.diagnosis_date, update_modified=False)

			# Update animal to pregnant
			if animal.meta.has_field("repro_status"):
				animal.db_set("repro_status", "Pregnant", update_modified=False)
			if animal.meta.has_field("custom_pregnancy_status"):
				animal.db_set("custom_pregnancy_status", "Confirmed", update_modified=False)
			if animal.meta.has_field("expected_calving_date") and service.meta.has_field(
				"expected_calving_date"
			):
				animal.db_set(
					"expected_calving_date", service.expected_calving_date, update_modified=False
				)

			# Create calving alert
			if service.meta.has_field("expected_calving_date") and service.expected_calving_date:
				alert_date = frappe.utils.add_days(
					service.expected_calving_date, -get_timing("calving_alert_lead_days")
				)

				existing_calving_todo = frappe.db.exists(
					{
						"doctype": "ToDo",
						"reference_type": "Livestock Event",
						"reference_name": self.related_service,
						"description": ["like", "%Calving Expected%"],
						"status": ["!=", "Cancelled"],
					}
				)

				if not existing_calving_todo and event_types.is_enabled("Calving"):
					todo = frappe.get_doc(
						{
							"doctype": "ToDo",
							"description": f"""{CALVING_SOON}<br>
                                    Animal: {self.animal}<br>
                                    Expected Date: {frappe.utils.formatdate(service.expected_calving_date)}<br>
                                    Service: {self.related_service}<br><br>
                                    <i>Prepare calving area and monitor closely.</i>""",
							"reference_type": "Livestock Event",
							"reference_name": self.related_service,
							"priority": "High",
							"date": alert_date,
							"status": "Open",
						}
					)
					todo.insert(ignore_permissions=True)
					pass

		elif self.diagnosis_result in ["Not Pregnant", "Aborted"]:
			service.db_set(
				"pregnancy_confirmation_status", self.diagnosis_result, update_modified=False
			)

			# Update animal to open
			if animal.meta.has_field("repro_status"):
				animal.db_set("repro_status", "Open", update_modified=False)
			if animal.meta.has_field("custom_pregnancy_status"):
				animal.db_set("custom_pregnancy_status", "Not Pregnant", update_modified=False)

		# Add comment to service
		service.add_comment("Info", text=f"""Updated by Pregnancy Diagnosis: {self.name}""")

	def before_submit(self):
		self.require_named_item()

	def require_named_item(self):
		"""An event whose type is set to "Must Name an Item" says what it used.

		The farm's choice, per event type: off by default, so an event can be
		recorded without stock. On submit, not on save, so a draft can be put
		down half-filled. Exempt: a backdated record (its stock is not moved
		anyway), a timeline mirror (its source holds the drugs), and a Natural
		service, which uses a bull and no straw.
		"""
		from upande_livestock.serverscripts.common import event_items, event_types

		if not event_items.must_name_item(self.event_type):
			return
		if self.get("custom_is_backdated") or self.get("reference_doctype"):
			return
		if self.event_type == "Service" and (self.get("service_type") or "").lower().startswith("natural"):
			return
		if any(row.item_code for row in self.get("drug_issues") or []):
			return
		frappe.throw(
			_("A {0} must say what it used: add the item before submitting.").format(self.event_type),
			title=_("Item required"),
		)

	def on_submit(self):
		beef_events.after_movement(self)
		if self.event_type == "Movement" and self.animal:
			# A band-move alert asks for exactly this move: settle it now rather
			# than at the nightly sweep.
			from upande_livestock.serverscripts.alerts.raise_alerts import (
				refresh_calf_alert,
				refresh_weight_alerts,
			)

			refresh_weight_alerts(self.animal)
			refresh_calf_alert(self.animal)

		# --------------------------------------------
		# RULE: Cow must calve before next pregnancy
		# --------------------------------------------

		if self.event_type == "Pregnancy Diagnosis" and self.diagnosis_result == "Confirmed":
			# 1. Get last confirmed pregnancy BEFORE this one
			last_pregnancy = frappe.db.get_list(
				"Livestock Event",
				filters={
					"animal": self.animal,
					"event_type": "Pregnancy Diagnosis",
					"diagnosis_result": "Confirmed",
					"docstatus": 1,
					"name": ["!=", self.name],
					"diagnosis_date": ["<=", self.diagnosis_date],
				},
				fields=["name", "diagnosis_date", "related_service"],
				order_by="diagnosis_date desc",
				limit=1,
			)

			if last_pregnancy:
				last_pregnancy_date = last_pregnancy[0].diagnosis_date
				last_pregnancy_service = last_pregnancy[0].related_service

				# 2. Check if a Calving OR an Abortion closed out that pregnancy.
				# An Abortion ends a pregnancy exactly as a Calving does — it
				# just never produces a calf — so it must satisfy this rule the
				# same way, or the cow could be re-served after an Abortion
				# (per close_pregnancy_after_abortion / Service Rule 2) but her
				# next pregnancy could never be confirmed.
				# As of this diagnosis's date: one dated after it has not happened yet.
				# So does a Pregnancy Diagnosis of "Aborted" on the same service: the
				# loss is recorded as a check, not always as an Abortion event.
				closed = frappe.db.sql(
					"""SELECT name FROM `tabLivestock Event`
					   WHERE animal = %(animal)s AND docstatus = 1
					   AND event_date > %(after)s AND event_date <= %(upto)s
					   AND (
					       event_type IN ('Calving', 'Abortion')
					       OR (event_type = 'Pregnancy Diagnosis' AND diagnosis_result = 'Aborted'
					           AND related_service = %(service)s)
					   )
					   LIMIT 1""",
					{"animal": self.animal, "after": last_pregnancy_date,
					 "upto": self.diagnosis_date, "service": last_pregnancy_service},
				)

				if not closed:
					frappe.throw(
						f"{self.animal} is already pregnant.\n\n"
						"The cow must calve before a new pregnancy can be recorded."
					)

		# After the rule above, not before it: nothing should be written onto a
		# service until the checks that could refuse this diagnosis have passed.
		# The rollback would undo it either way, but a hook that writes and then
		# throws is a hook whose order nobody can reason about.
		self.settle_related_service()
		self.refresh_calving_birth_count()
		self.close_pregnancy_after_abortion()
		self.post_stock_issue()
		# On submit, not validate: a draft calving is somebody still typing, and
		# moving a cow out of the dry herd on a draft is a move nothing reverses.
		# validate also runs twice — once at insert, once at submit — which would
		# have made the move race its own second attempt.
		if self.event_type == "Calving":
			self.settle_service_by_calving()
			self.move_dam_after_calving()
		elif self.event_type == "Drying Off":
			self.move_after_drying_off()
		self.refresh_repro_state()

	def refresh_repro_state(self):
		"""The animal shows her newest breeding event, not the one saved last.

		Heat Detection is replayed by recompute_repro_state but does not trigger it:
		a heat has never changed an animal's status on its own.
		"""
		if self.animal and self.event_type in ("Service", "Pregnancy Diagnosis", "Calving", "Abortion"):
			recompute_repro_state(self.animal)

	def on_cancel(self):
		self.cancel_drying_off_movement()
		self.refresh_calving_birth_count()
		self.undo_movement()
		self.cancel_own_stock_issue()
		self.undo_feed_mixing()
		# What a Service, diagnosis, calving, birth or selection move stamped on the
		# animal is taken back with it (see common/beef_events.undo_event).
		beef_events.undo_event(self)
		# Last, so the breeding fields are Kaitet's date-ordered replay of what
		# still stands (a dried-off, still-pregnant cow stays Dry), not the
		# simpler re-derivation undo_event just wrote.
		self.refresh_repro_state()

	def undo_feed_mixing(self):
		"""Take back the mixing a cancelled feeding gave out.

		A feed run mixes a batch (Work Order, a transfer of the ingredients, a
		manufacture) and issues all of it. Cancelling the feeding put the batch
		back on the shelf but left it made: the ingredients stayed consumed for
		a mix nobody fed. Undone in reverse: the manufacture, then the transfer,
		then the Work Order. Runs after the issue is cancelled, so the batch is
		back in the store for the manufacture to be reversed against.
		"""
		if self.event_type != "Feeding" or not self.get("feed_work_order"):
			return
		# the paddock transfer (if the herd has a paddock) went out after the manufacture: back first
		order = {"Material Transfer": -1, "Manufacture": 0, "Material Transfer for Manufacture": 1}
		entries = frappe.get_all(
			"Stock Entry",
			filters={"work_order": self.feed_work_order, "docstatus": 1},
			fields=["name", "purpose"],
		)
		for row in sorted(entries, key=lambda r: order.get(r.purpose, 2)):
			entry = frappe.get_doc("Stock Entry", row.name)
			entry.flags.ignore_permissions = True
			entry.cancel()
		if frappe.db.get_value("Work Order", self.feed_work_order, "docstatus") == 1:
			wo = frappe.get_doc("Work Order", self.feed_work_order)
			wo.flags.ignore_permissions = True
			wo.cancel()

	def cancel_own_stock_issue(self):
		"""Take back the Material Issue this event posted.

		Cancelling an event used to leave its issue standing — a cancelled
		Feeding kept the store short of feed nobody gave, and the day still read
		as fed. The Stock Entry does not link back here, so Frappe never asked.

		Only the event's OWN issue. A batch issue (a whole herd's deworming) is
		stamped on every event it covers, so while another of them stands the
		issue stays, and the user is told it did. A mirror event owns no stock.
		"""
		if not self.stock_entry or self.reference_doctype:
			return
		status = frappe.db.get_value("Stock Entry", self.stock_entry, "docstatus")
		if status not in (0, 1):
			return
		others = frappe.db.count(
			"Livestock Event",
			{"stock_entry": self.stock_entry, "docstatus": 1, "name": ["!=", self.name]},
		)
		if status == 0:
			# A draft waiting for stock: nothing to put back, and nothing must
			# post later for an event that no longer stands.
			if not others:
				livestock_stock.discard_draft(self.stock_entry)
			return
		if others:
			frappe.msgprint(
				_("{0} also covers {1} other event(s), so its stock was left as it is.").format(
					self.stock_entry, others
				),
				indicator="orange",
				alert=True,
			)
			return
		issue = frappe.get_doc("Stock Entry", self.stock_entry)
		issue.flags.ignore_permissions = True
		issue.cancel()

	def undo_movement(self):
		"""Put the animal back where a cancelled Movement took her from.

		Cancelling the move used to leave the animal in the herd it had put her
		in, and both headcounts untouched — so a move recorded by mistake could
		be cancelled and the mistake stayed. Now that a calving moves the dam,
		cancelling a calving that was entered wrongly has to be able to undo it.

		Skipped when she is no longer in the herd this move delivered her to: a
		later move has already superseded this one, and dragging her back would
		undo that instead.
		"""
		if self.event_type != "Movement" or not self.animal or not self.new_herd:
			return
		from upande_livestock.serverscripts.common.animal import recompute_herd_count

		if frappe.db.get_value("Animal", self.animal, "current_herd") != self.new_herd:
			return
		# A later move stands (a back-recorded move from a birth's retro path is
		# followed by the move that brought her where she is): where she is now
		# is that move's doing, not this one's.
		if frappe.db.exists("Livestock Event", {
			"animal": self.animal, "event_type": "Movement", "docstatus": 1,
			"event_date": [">", self.event_date], "name": ["!=", self.name]}):
			return
		frappe.db.set_value("Animal", self.animal, "current_herd", self.current_herd or None,
		                    update_modified=False)
		recompute_herd_count(self.new_herd)
		if self.current_herd:
			recompute_herd_count(self.current_herd)

	def _type_consumes_drugs(self):
		"""Whether this event type posts stock: its Livestock Event Type says so
		(Posts Stock Entry, with item groups). See common.event_items."""
		if not self.event_type:
			return False
		from upande_livestock.serverscripts.common import event_items, event_types

		return event_items.consumes_items(self.event_type)

	def stock_herd(self):
		"""The herd this event's stock is charged to: the animal's, at the event."""
		return self.get("current_herd") or livestock_cost_center.herd_of(self.animal)

	def post_stock_issue(self):
		"""Issue whatever this event consumed out of stock.

		An event whose type posts stock (Settings → Stock) issues its
		`drug_issues` rows — the straw of a ticked Service among them. When the
		store cannot cover them the event stands and the issue is a draft — see
		livestock_stock.

		Guarded by `self.stock_entry` so an amend or a re-submit cannot post a
		second issue for the same event. That guard is also how a batch issue
		works: api/operations posts one Material Issue for a whole herd's
		deworming and stamps it on every event, so each event finds it already
		set and does not post its own.
		"""
		if self.stock_entry:
			return

		# A mirror event does not own its stock. Livestock Diagnosis and Livestock
		# Health Case create one of these through sync_event_for purely to put
		# themselves on the animal's timeline; the drug rows and the Material Issue
		# live on the source document, which posts them itself. Without this the
		# mirror would warn "recorded with no drugs issued" for every check-up.
		if self.reference_doctype:
			return

		# A backdated event records what was consumed without moving it. The
		# store's balance today is the result of what has actually been issued
		# from it; rewriting it for a treatment given in March would make the
		# shelf and the ledger disagree in the present to make them agree in the
		# past. The rows stay on the document and the flag marks them, so a
		# reconciliation can post them deliberately later.
		#
		# Unless the store could not have covered them on the day: then there is
		# nothing on the shelf for a reconciliation to find, and the issue is put
		# down as a draft placeholder dated the event's day, waiting on the
		# Transactions page (stock.placeholder_if_short).
		if backdate.suppresses_stock(self, self.get("custom_is_backdated")):
			if self.backdated_placeholder():
				return
			if self.get("drug_issues") or self.get("semen_item"):
				self.db_set("custom_unposted_drugs", 1, update_modified=False)
			return

		rows, what = [], None
		# Whether an event posts stock is its event type's rule, Service included:
		# not ticked, nothing is issued. The legacy straw fields are still
		# written by an unticked Service and READ — a calf's record finds its
		# sire there on old services — but they post nothing.
		if event_items.consumes_items(self.event_type):
			what = self.event_type
			# A line that names no store comes off the event type's Default Store.
			default_wh = event_items.default_store(self.event_type)
			for row in self.drug_issues or []:
				rows.append(
					{
						"item_code": row.item_code,
						"qty": row.qty,
						"warehouse": row.source_warehouse or default_wh,
						"batch_no": row.batch_no,
						"uom": row.uom,
					}
				)
			if not rows:
				# The reason 93 vaccinations consumed nothing: an empty drug table
				# passed silently. It still saves — a procedure genuinely may use
				# nothing — but it no longer does so quietly.
				frappe.msgprint(
					_("{0} recorded with no drugs issued. Nothing was taken out of the store.").format(
						self.event_type
					),
					alert=True,
					indicator="orange",
				)

		if not rows:
			return

		name = livestock_stock.issue_items(
			rows,
			remarks=f"Livestock {what} - {self.animal} - {self.name}",
			what=what,
			posting_date=self.event_date,
			employee=self.operator,
			# The animal's herd carries the cost centre: with no settings row and
			# no company default nothing else names one and ERPNext refuses.
			herd=self.stock_herd(),
			# Short: the event stands and the issue waits as a draft.
			draft_if_short=True,
		)
		if name:
			self.db_set("stock_entry", name, update_modified=False)
			# Each drug row keeps its own pointer at the issue, which is what
			# Livestock Drug Issue.stock_entry_ref exists for.
			for row in self.drug_issues or []:
				if row.item_code:
					row.db_set("stock_entry_ref", name, update_modified=False)

	def settle_service_by_calving(self):
		"""A calving from a service nobody diagnosed confirms that service.

		A birth may now be recorded against a service whose date puts it inside
		the birth window, with no pregnancy diagnosis (common/birth_window). The
		calf is the proof the service held; left Pending, the cow would sit on
		the pregnancy-check list and read "Served" for ever. Cancelling the
		calving puts it back to Pending (beef_events._undo_calving).
		"""
		if not self.custom_related_pregnancy:
			return
		status = frappe.db.get_value("Livestock Event", self.custom_related_pregnancy,
		                             "pregnancy_confirmation_status")
		if status not in (None, "", "Pending"):
			return
		frappe.db.set_value("Livestock Event", self.custom_related_pregnancy, {
			"pregnancy_confirmation_status": SERVICE_HELD,
			"pregnancy_confirmation_date": self.event_date,
		}, update_modified=False)
		for todo in frappe.get_all("ToDo", filters={
			"reference_type": "Livestock Event", "reference_name": self.custom_related_pregnancy,
			"status": "Open"}, pluck="name"):
			frappe.db.set_value("ToDo", todo, "status", "Closed", update_modified=False)

	def backdated_placeholder(self):
		"""A draft issue for a backdated event the store was short for on the day.

		Returns its name, or None when the store had it (or nothing is issued).
		The placeholder IS the posting, so the event is not also flagged
		unposted for a reconciliation to post a second time."""
		if not event_items.consumes_items(self.event_type):
			return None
		default_wh = event_items.default_store(self.event_type)
		rows = [
			{"item_code": row.item_code, "qty": row.qty, "warehouse": row.source_warehouse or default_wh,
			 "batch_no": row.batch_no, "uom": row.uom}
			for row in self.drug_issues or [] if row.item_code
		]
		name = livestock_stock.placeholder_if_short(
			rows,
			remarks=f"Livestock {self.event_type} - {self.animal} - {self.name}",
			posting_date=self.event_date,
			what=self.event_type,
			employee=self.operator,
			herd=self.stock_herd(),
		)
		if not name:
			return None
		self.db_set("stock_entry", name, update_modified=False)
		for row in self.drug_issues or []:
			if row.item_code:
				row.db_set("stock_entry_ref", name, update_modified=False)
		return name

	def refresh_calving_birth_count(self):
		"""Recount the Birth events linked to this event's related calving, and
		warn (never block) if that leaves the calving's recorded and expected
		counts disagreeing.

		The warning has to fire from here — a Birth event's own submit/cancel —
		rather than from the Calving's on_submit. A Calving must already be
		submitted, with births_recorded still 0, before any Birth event can even
		reference it via related_calving; and this method updates the parent via
		a raw db.set_value, which does not re-trigger the Calving's own
		on_submit. A check placed only on Calving submission could therefore
		never actually see a mismatch. This is a warning, not a throw: farms
		legitimately record calves the next morning, and blocking submission
		would push staff to falsify custom_no_of_calves instead.

		The count refresh below is unconditional — births_recorded must stay
		accurate after every single Birth submit or cancel, batch or not. Only
		the *message* is suppressed mid-batch: serverscripts.breeding.record_calf_births
		sets frappe.flags.suppress_calving_mismatch_warning around its own loop,
		so that inserting calf 1 of an eventual 3 does not warn about a mismatch
		that the batch itself is about to resolve two calves later. A single
		Birth submitted or cancelled outside that loop — from the desk form, or
		via a one-calf record_calf_births call — still warns immediately, since
		flags.suppress_calving_mismatch_warning is unset (falsy) on that path.
		"""
		if not self.related_calving:
			return
		count = frappe.db.count(
			"Livestock Event",
			{"related_calving": self.related_calving, "event_type": "Birth", "docstatus": 1},
		)
		frappe.db.set_value(
			"Livestock Event", self.related_calving, "births_recorded", count, update_modified=False
		)

		if not frappe.flags.get("suppress_calving_mismatch_warning"):
			warn_on_calving_mismatch(self.related_calving)
