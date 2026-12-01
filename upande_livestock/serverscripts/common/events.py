"""The one place every write endpoint builds a Livestock Event.

Movement, Heat Detection, Drying Off, Service, Pregnancy Diagnosis and
Abortion are all the same doctype with a different `event_type`, so
`new_livestock_event` is what keeps their common fields — the operator, the
canonical `event_date` — from being set five slightly different ways.
"""

import frappe

from upande_livestock.serverscripts.common import backdate
from upande_livestock.serverscripts.common.employee import employee_or_throw
from upande_livestock.serverscripts.common.vet import resolve_vet


#: The event types a vet may be named on (Livestock Event's `vet` field shows for
#: these). Keep in step with that field's depends_on.
VET_EVENT_TYPES = (
	"Treatment", "Check Up", "Vaccination", "Deworming", "Hoof Trimming",
	"Dehorning", "Pregnancy Diagnosis", "Drying Off",
)


def new_livestock_event(d, event_type, date_key=None, derived=False, retro=False):
	"""Build an unsaved Livestock Event of `event_type`.

	`event_date` is the canonical date for every event type: livestock_guards.py
	keys its age and interval rules on it, and the desk form relabels it per type
	("Service Date", "Movement Date", "Diagnosis Date"). A form that collects only
	the type-specific date therefore passes `date_key` so that date also becomes
	`event_date`. Without it a backdated entry stored the right `service_date` and
	an `event_date` of today, leaving the two out of step and the interval guards
	reading the wrong day.

	`derived=True` is for events the system itself dates in the past (see
	common/natural_service): they skip the backdating-window refusal.

	`retro=True` is for the records a birth's retro path back-records (see
	common/birth_window): the caller has already decided this user may write
	history — a Livestock Manager may with the window closed — so the window's
	refusal is not asked a second time. Stamped backdated like any other.

	The same date decides whether this is a historical record. `backdate.resolve`
	uses exactly the precedence above, so the date the event carries and the date
	it is judged by are the same date by construction rather than by agreement.
	"""
	event_date, is_backdated = backdate.resolve(d, date_key)
	# A record the SYSTEM dated (a natural service worked out from a perceived
	# conception date or a calving) is not the user backdating, so a closed window
	# does not refuse it; it is still stamped backdated. Otherwise the window, or
	# the narrow flagged-animal allowance, decides.
	if not derived and not retro:
		backdate.assert_allowed(is_backdated, d.get("animal"), event_type)

	doc = frappe.new_doc("Livestock Event")
	doc.animal = d.get("animal")
	doc.event_type = event_type
	doc.event_date = event_date
	doc.operator = employee_or_throw(d.get("operator"))
	doc.remarks = d.get("remarks")
	if event_type in VET_EVENT_TYPES:
		# Named, or the signed-in vet; a refusal for a disabled or unknown one.
		doc.vet = resolve_vet(d)
	backdate.stamp(doc, is_backdated)
	return doc
