# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Animals standing in a herd their records do not support.

A herd says something about the animal in it. A cow in a milking herd has
calved; a cow in Steamers or Incalf Heifers is carrying; a heifer in the
service herd is not yet. When the farm moves animals by its own herd list
before the breeding history behind those moves is on the system, the herd and
the records disagree, and the record that is missing is history: it has to be
entered BACKDATED. This module finds those animals and says, for each, what is
missing and which record to enter first.

WHAT A HERD MEANS COMES FROM SETTINGS, never from its name — the same tables
the movement engine reads (`herd_movement.milking_herds`, `dry_herds`,
`in_calf_herds`, the growth ladder's service rung):

  * MILKING — Settings' milking herds.
  * CARRYING — the dry/steamer herd, the in-calf heifer herd and Settings'
    in-calf herds, minus anything that is also a milking or service herd (a
    herd listed as both cannot say either).
  * SERVICE — the ladder's "exits on service" rung, minus milking herds (a cow
    in milk is served in her milking herd, and being in calf there is normal).

THE RULES

  ``uncalved_in_milk``   in a milking herd, and no calving since her last
                         drying off — or none at all. Animal.last_calving_date
                         counts as a calving: legacy cows loaded with a date
                         and no Calving event are not news.
  ``open_in_dry_herd``   in a carrying herd and not carrying: no confirmed
                         pregnancy still open. Skipped when she calved after
                         arriving there — she is owed a move, not history.
  ``carrying_in_service`` in the service herd although a pregnancy confirmed
                         on or before the day she was moved there is still
                         open. A pregnancy confirmed after she arrived is a
                         move the farm has not made yet (the movement
                         suggestions cover it), not missing history.

WHICH RECORD FIRST. A calving can only be recorded against a confirmed
pregnancy, and a diagnosis only against an open service — the server refuses
both otherwise. So each row names the first record in that chain that is not
there yet (`step`), and the animal stays on the list, one step further on, until
the record that settles her herd is in.

THE ALLOWANCE. While Backdating Open is off, a backdated write is refused
(`backdate.assert_allowed`). For an animal on this list, and only for the event
types that can settle her row, it is let through — the same history-load
amnesty the window gives, narrowed to the animals the farm's herd list has
already vouched for. `allows()` is what backdate.py asks.
"""

import frappe
from frappe import _
from frappe.utils import formatdate, getdate

from upande_livestock.serverscripts.common import herd_movement as hm
from upande_livestock.serverscripts.common.animal import RETIRED_STATUSES

UNCALVED_IN_MILK = "uncalved_in_milk"
OPEN_IN_DRY_HERD = "open_in_dry_herd"
CARRYING_IN_SERVICE = "carrying_in_service"

#: Order the groups are shown in, and the one heading each carries.
RULES = (UNCALVED_IN_MILK, OPEN_IN_DRY_HERD, CARRYING_IN_SERVICE)
HEADINGS = {
	UNCALVED_IN_MILK: "In a milking herd with no calving recorded",
	OPEN_IN_DRY_HERD: "In a dry or in-calf herd with no confirmed pregnancy",
	CARRYING_IN_SERVICE: "In the service herd while recorded in calf",
}

#: The desk view and the phone screen each event type is recorded on.
VIEW = {
	"Service": "service",
	"Pregnancy Diagnosis": "diagnosis",
	"Calving": "calving",
	"Abortion": "abortion",
}
#: On the phone an abortion is an outcome on the Calving screen.
PHONE = {"Service": "service", "Pregnancy Diagnosis": "pd", "Calving": "calving", "Abortion": "calving"}

#: What may be backdated for an animal on each rule, whatever step she is on:
#: every record in the chain that can settle her row.
ALLOWED_TYPES = {
	UNCALVED_IN_MILK: ("Service", "Pregnancy Diagnosis", "Calving"),
	OPEN_IN_DRY_HERD: ("Service", "Pregnancy Diagnosis"),
	CARRYING_IN_SERVICE: ("Abortion", "Calving"),
}


def herd_classes():
	"""(milking, carrying, service) as sets of herd names, from Settings."""
	s = hm.settings()
	milking = set(hm.milking_herds())
	service = {r["herd"] for r in hm.growth_ladder() if r["exits_on_service"]} - milking
	carrying = set(hm.dry_herds()) | set(hm.in_calf_herds())
	if s.get("incalf_heifer_herd"):
		carrying.add(s.get("incalf_heifer_herd"))
	carrying -= milking | service
	return milking, carrying, service


def _d(value):
	return getdate(value) if value else None


def _facts(names):
	"""{animal: facts} for the breeding history the rules read, in a few queries."""
	out = {n: {"calving": None, "abortion": None, "drying": None, "confirmed": None,
	           "pending": False, "carrying": False} for n in names}
	if not names:
		return out
	args = {"names": tuple(names)}
	for r in frappe.db.sql(
		"""SELECT animal, event_type, MAX(event_date) AS last
		FROM `tabLivestock Event`
		WHERE docstatus = 1 AND animal IN %(names)s
		  AND event_type IN ('Calving', 'Abortion', 'Drying Off')
		GROUP BY animal, event_type""",
		args, as_dict=True,
	):
		key = {"Calving": "calving", "Abortion": "abortion", "Drying Off": "drying"}[r.event_type]
		out[r.animal][key] = _d(r.last)
	for r in frappe.db.sql(
		"""SELECT animal, MAX(event_date) AS last
		FROM `tabLivestock Event`
		WHERE docstatus = 1 AND animal IN %(names)s
		  AND event_type = 'Pregnancy Diagnosis' AND diagnosis_result = 'Confirmed'
		GROUP BY animal""",
		args, as_dict=True,
	):
		out[r.animal]["confirmed"] = _d(r.last)
	for r in frappe.db.sql(
		"""SELECT DISTINCT animal FROM `tabLivestock Event`
		WHERE docstatus = 1 AND animal IN %(names)s
		  AND event_type = 'Service' AND pregnancy_confirmation_status = 'Pending'""",
		args, as_dict=True,
	):
		out[r.animal]["pending"] = True
	# Carrying: exactly herd_movement.carrying_animals' rule, so this list and
	# the abortion/calving screens agree on who is in calf.
	for r in frappe.db.sql(
		"""SELECT DISTINCT s.animal FROM `tabLivestock Event` s
		WHERE s.docstatus = 1 AND s.animal IN %(names)s
		  AND s.event_type = 'Service' AND s.pregnancy_confirmation_status = 'Confirmed'
		  AND NOT EXISTS (
		      SELECT 1 FROM `tabLivestock Event` c
		      WHERE c.animal = s.animal AND c.docstatus = 1
		        AND c.event_type IN ('Calving', 'Abortion')
		        AND c.event_date >= s.service_date)""",
		args, as_dict=True,
	):
		out[r.animal]["carrying"] = True
	return out


def _arrivals(rows):
	"""{animal: date of the latest submitted Movement into her current herd}."""
	names = [r.name for r in rows]
	if not names:
		return {}
	herd_of = {r.name: r.current_herd for r in rows}
	out = {}
	for r in frappe.db.sql(
		"""SELECT animal, new_herd, MAX(event_date) AS arrived
		FROM `tabLivestock Event`
		WHERE docstatus = 1 AND event_type = 'Movement' AND animal IN %(names)s
		GROUP BY animal, new_herd""",
		{"names": tuple(names)}, as_dict=True,
	):
		if r.new_herd == herd_of.get(r.animal):
			out[r.animal] = _d(r.arrived)
	return out


def _step(event_type, then=None):
	label = {
		"Service": _("Record the service"),
		"Pregnancy Diagnosis": _("Record the pregnancy check"),
		"Calving": _("Record her calving"),
		"Abortion": _("Record the abortion"),
	}[event_type]
	return {"event_type": event_type, "view": VIEW[event_type], "phone": PHONE[event_type],
	        "label": label, "then": then}


def _judge(a, f, arrived, milking, carrying, service):
	"""The row for one animal, or None when her herd and records agree."""
	herd = a.current_herd
	last_calving = max([d for d in (f["calving"], _d(a.last_calving_date)) if d], default=None)

	if herd in milking:
		dried_since = f["drying"] and (not last_calving or f["drying"] > last_calving)
		if last_calving and not dried_since:
			return None
		missing = (
			_("Dried off on {0} and no calving recorded since").format(formatdate(f["drying"]))
			if dried_since else _("No calving recorded")
		)
		if f["carrying"]:
			step = _step("Calving")
		elif f["pending"]:
			step = _step("Pregnancy Diagnosis", then=_("then her calving"))
		else:
			step = _step("Service", then=_("then the pregnancy check and her calving"))
		return UNCALVED_IN_MILK, missing, step, [_step("Calving")] if step["event_type"] != "Calving" else []

	if herd in carrying:
		if f["carrying"]:
			return None
		if last_calving and arrived and last_calving >= arrived:
			return None  # calved here: she is owed a move, not history
		missing = _("No confirmed pregnancy")
		if f["pending"]:
			step = _step("Pregnancy Diagnosis")
		else:
			step = _step("Service", then=_("then the pregnancy check"))
		return OPEN_IN_DRY_HERD, missing, step, []

	if herd in service:
		if not f["carrying"] or not arrived or not f["confirmed"] or f["confirmed"] > arrived:
			return None
		missing = _("Confirmed in calf on {0}, and no abortion or calving recorded since").format(
			formatdate(f["confirmed"]))
		return CARRYING_IN_SERVICE, missing, _step("Abortion"), [_step("Calving")]

	return None


def rows(animal=None):
	"""Every animal whose herd contradicts her records, as display rows.

	`animal` narrows to one (the animal page, and the write-time allowance).
	"""
	milking, carrying, service = herd_classes()
	herds = milking | carrying | service
	if not herds:
		return []
	filters = {
		"current_herd": ["in", list(herds)],
		"status": ["not in", RETIRED_STATUSES],
		"disabled": 0,
	}
	if animal:
		filters["name"] = animal
	animals = frappe.get_all(
		"Animal", filters=filters,
		fields=["name", "tag_number", "burn_name", "current_herd", "last_calving_date", "sex"],
		limit_page_length=0,
	)
	animals = [a for a in animals if (a.sex or "Female") != "Male"]
	facts = _facts([a.name for a in animals])
	arrivals = _arrivals(animals)

	out = []
	for a in animals:
		judged = _judge(a, facts[a.name], arrivals.get(a.name), milking, carrying, service)
		if not judged:
			continue
		rule, missing, step, alternatives = judged
		since = arrivals.get(a.name)
		out.append({
			"animal": a.name,
			"label": a.burn_name or a.tag_number or a.name,
			"burn_name": a.burn_name or "",
			"book_number": a.tag_number or "",
			"herd": a.current_herd,
			"since": str(since) if since else None,
			"rule": rule,
			"missing": missing,
			"action": step["label"] + (", " + step["then"] if step.get("then") else ""),
			"step": step,
			"alternatives": alternatives,
			"allowed": list(ALLOWED_TYPES[rule]),
		})
	order = {r: i for i, r in enumerate(RULES)}
	out.sort(key=lambda r: (order[r["rule"]], r["herd"] or "", r["label"]))
	return out


def grouped(found):
	"""The rows as the banner shows them: one group per rule, in RULES order."""
	groups = []
	for rule in RULES:
		members = [r for r in found if r["rule"] == rule]
		if members:
			groups.append({"rule": rule, "heading": HEADINGS[rule], "rows": members})
	return groups


def allows(animal, event_type):
	"""May `event_type` be backdated for `animal` while the window is closed?

	Only when she is on the list and that type is one of the records that can
	settle her row.
	"""
	if not animal or not event_type:
		return False
	return any(event_type in r["allowed"] for r in rows(animal))


# ---------------------------------------------------------------------------
# the daily digest
# ---------------------------------------------------------------------------

#: The Livestock Alert kind the digest is raised as. Farm-wide: no animal.
KIND = "Records Need Backdating"


def digest_message(count):
	return _("The data below needs to be backdated — {0} {1} in a herd {2} records don't support.").format(
		count, _("animal is") if count == 1 else _("animals are"), _("her") if count == 1 else _("their"))


def raise_digest():
	"""Raise today's one digest alert and notify the people who record breeding.

	One alert a day, not one per animal: yesterday's open digest is dismissed
	("replaced") and today's raised, so the bell rings once a morning while
	there is history to enter, and stops the day the list is empty (the open
	digest is then dismissed as settled). Running twice in a day refreshes
	today's count and notifies nobody twice.

	Does not commit; `daily_digest` (what hooks.py runs) does.
	"""
	from frappe.utils import today as _today

	from upande_livestock.serverscripts.common import notifications

	found = rows()
	open_rows = frappe.get_all(
		"Livestock Alert", filters={"alert_kind": KIND, "status": "Open"},
		fields=["name", "alert_date"], order_by="creation desc",
	)
	if not found:
		for r in open_rows:
			frappe.db.set_value("Livestock Alert", r.name, {
				"status": "Dismissed",
				"action_notes": _("Cleared automatically on {0}: nothing left to backdate.").format(_today()),
			}, update_modified=False)
		return {"animals": 0, "alert": None, "notified": 0}

	counts = {}
	for r in found:
		counts[r["rule"]] = counts.get(r["rule"], 0) + 1
	detail = {"count": len(found), "by_rule": counts, "animals": [r["animal"] for r in found][:500]}
	message = digest_message(len(found))

	today_row = next((r for r in open_rows if str(r.alert_date) == _today()), None)
	for r in open_rows:
		if today_row and r.name == today_row.name:
			continue
		frappe.db.set_value("Livestock Alert", r.name, {
			"status": "Dismissed",
			"action_notes": _("Replaced by the digest of {0}.").format(_today()),
		}, update_modified=False)

	if today_row:
		name = today_row.name
		frappe.db.set_value("Livestock Alert", name, {
			"message": message, "detail": frappe.as_json(detail)}, update_modified=False)
	else:
		doc = frappe.new_doc("Livestock Alert")
		doc.alert_kind = KIND
		doc.alert_date = _today()
		doc.severity = "Overdue"
		doc.message = message
		doc.detail = frappe.as_json(detail)
		doc.insert(ignore_permissions=True)
		name = doc.name

	already = set(frappe.get_all(
		"Notification Log", filters={"document_type": notifications.ANCHOR, "document_name": name},
		pluck="for_user"))
	audience = [u for u in notifications.audience_for_alert(KIND) if u not in already]
	body = "<b>{}</b> · {}".format(
		frappe.utils.escape_html(KIND),
		" · ".join("{}: {}".format(frappe.utils.escape_html(HEADINGS[k]), v) for k, v in counts.items()),
	)
	sent = notifications.notify(audience, frappe.utils.escape_html(message), body,
	                            notifications.ANCHOR, name) if audience else []
	return {"animals": len(found), "alert": name, "notified": len(sent)}


def daily_digest():
	"""The scheduler's entry point: raise the digest, then commit it."""
	result = raise_digest()
	frappe.db.commit()
	return result
