# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""What an animal's number is, and who is allowed to have which one.

A039/26 is a heifer born in 2026, the thirty-ninth of her year. B013/26 is a
bull born in the same year — the two series run independently, which the farm's
own register proves: B013/26 through B024/26 sit alongside A002/26 through
A039/26.

The number IS the record name. That is a reversal of an earlier decision, which
refused it because four register entries are not numbers at all and ninety-two
animals had none, and "a naming scheme that cannot name every record is not a
naming scheme". The objection was right. `allocate` answers it: anything the
register cannot name is given the next free number in its birth year, so the
scheme now names everything.

`taken` reads Animal.name and nothing else. `Animal.book_number` keeps the
register's own words — including the entries that are not numbers — as evidence
of what the paper said, not as a second authority to disagree with this one.
"""

import re

import frappe
from frappe import _
from frappe.utils import getdate, today

PREFIX_BY_SEX = {"Female": "A", "Male": "B"}
PATTERN = re.compile(r"^([AB])(\d{3})/(\d{2})$")

# The register's two transcription habits: a letter O standing in for a zero —
# sometimes twice, as in BOO9/26 — and a backslash for the separator. The
# sequence is matched as "three characters that are digits or the letter O"
# rather than by enumerating where the O may fall, because the habit is
# "type O for zero", not a rule about position.
_SHAPE = re.compile(r"^([AB])([O0-9]{3})/(\d{2})$", re.I)

MAX_SEQ = 999


def prefix_for_sex(sex):
	"""The letter an animal of this sex is numbered under.

	Throws rather than defaulting: a calf whose sex never arrived would
	otherwise be silently numbered as a heifer and join the milking ladder.
	"""
	prefix = PREFIX_BY_SEX.get((sex or "").strip().title())
	if not prefix:
		frappe.throw(_("Sex must be Female or Male to give an animal a number — got {0}.").format(
			sex or "nothing"))
	return prefix


def format_id(prefix, seq, yy):
	"""A039/26 from its three parts."""
	return "{}{:03d}/{:02d}".format(prefix, int(seq), int(yy) % 100)


def parse(animal_id):
	"""The three parts of a number, or None when it is not one."""
	m = PATTERN.match((animal_id or "").strip().upper())
	if not m:
		return None
	yy = int(m.group(3))
	return {
		"prefix": m.group(1),
		"seq": int(m.group(2)),
		"yy": yy,
		"year": 2000 + yy,
		"id": m.group(0).upper(),
	}


def tidy(raw):
	"""Correct a register entry's transcription, without inventing one.

	A letter O wherever a zero belongs, and a backslash for the separator.
	Anything this cannot recognise comes back exactly as found — guessing at ELLA
	or 23:29 is how a wrong number becomes the record.
	"""
	b = (raw or "").strip().replace("\\", "/")
	m = _SHAPE.match(b)
	if not m:
		return b
	seq = m.group(2).upper().replace("O", "0")
	return "{}{}/{}".format(m.group(1).upper(), seq, m.group(3))


# A number the farm wrote into a display name — "BO05/26 (Bull)", "AO06/26 (Cow)".
# Anchored on a word boundary so it cannot pick a fragment out of a longer token.
_EMBEDDED = re.compile(r"(?:^|[^A-Z0-9])([AB][O0-9]{3}[/\\]\d{2})(?:$|[^0-9])", re.I)


def extract(text):
	"""The register number inside a piece of text, tidied, or "".

	Ten animals here were never given a book number but carry one in their
	display name, where somebody typed it because there was nowhere else to put
	it. Reading it back is not guesswork — it is the same string the register
	uses, in the wrong field.
	"""
	m = _EMBEDDED.search((text or "").upper())
	if not m:
		return ""
	out = tidy(m.group(1))
	return out if parse(out) else ""


def year_of(birth_date=None):
	"""The two-digit year a number born on this date belongs to."""
	return getdate(birth_date or today()).year % 100


def taken(prefix, yy):
	"""Every sequence already used in this prefix and year.

	Reads the record name, which is the number. A LIKE on an indexed primary key
	costs nothing and cannot disagree with itself.
	"""
	pattern = "{}___/{:02d}".format(prefix, int(yy) % 100)
	rows = frappe.get_all("Animal", filters=[["name", "like", pattern]], pluck="name",
	                      limit_page_length=0)
	out = set()
	for name in rows:
		got = parse(name)
		if got and got["prefix"] == prefix and got["yy"] == int(yy) % 100:
			out.add(got["seq"])
	return out


def next_free(prefix, yy, used=None):
	"""The number a new animal of this prefix and year should get.

	One past the high-water mark, not the lowest hole. A calf born today is the
	next one in the book; the holes are offered when somebody is correcting a
	number by hand, which is a different question.
	"""
	used = taken(prefix, yy) if used is None else used
	nxt = (max(used) + 1) if used else 1
	if nxt > MAX_SEQ:
		# Fall back into the holes rather than refuse a birth outright.
		holes = gaps(prefix, yy, limit=1, used=used)
		if not holes:
			frappe.throw(_("Every number from 001 to {0} is used for 20{1}.").format(MAX_SEQ, yy))
		return holes[0]
	return nxt


def gaps(prefix, yy, limit=12, used=None):
	"""Free numbers below the high-water mark, lowest first.

	Only below it: everything above is free, and listing it would bury the
	handful that are actually interesting.
	"""
	used = taken(prefix, yy) if used is None else used
	if not used:
		return []
	high = max(used)
	out = []
	for n in range(1, high):
		if n not in used:
			out.append(n)
			if len(out) >= limit:
				break
	return out


def describe_gaps(prefix, yy, limit=12, used=None):
	"""'25, 26, 28-31' — runs collapsed, because a list of forty reads as noise."""
	holes = gaps(prefix, yy, limit=limit, used=used)
	if not holes:
		return ""
	runs, start, prev = [], holes[0], holes[0]
	for n in holes[1:]:
		if n == prev + 1:
			prev = n
			continue
		runs.append((start, prev))
		start = prev = n
	runs.append((start, prev))
	return ", ".join(
		"{:03d}".format(a) if a == b else "{:03d}-{:03d}".format(a, b) for a, b in runs
	)


def _series_key(prefix, yy):
	return "ANIMALNO-{}-{:02d}".format(prefix, int(yy) % 100)


def claim(prefix, yy):
	"""Take the next free sequence for this prefix and year, race-safely.

	The counter is a row in Frappe's own `tabSeries`, read with SELECT ... FOR
	UPDATE. The row lock is held until the request's transaction ends, so two
	calvings arriving together queue behind each other and cannot read the same
	number — which `max(taken) + 1` on its own cannot promise. The row is seeded
	from what the register already holds, and every claim still steps past any
	number that exists (one typed in by hand, or loaded by an import that never
	touched the counter), so the counter can only ever be behind reality, never
	hand out something taken.
	"""
	key = _series_key(prefix, yy)
	# INSERT IGNORE so the first caller of a year creates the row and a racing
	# one does not fail; the FOR UPDATE below then serialises them.
	frappe.db.sql("INSERT IGNORE INTO `tabSeries` (`name`, `current`) VALUES (%s, 0)", key)
	current = frappe.db.sql(
		"SELECT `current` FROM `tabSeries` WHERE `name`=%s FOR UPDATE", key)[0][0]
	used = taken(prefix, yy)
	nxt = max(int(current or 0), max(used) if used else 0) + 1
	while nxt in used:
		nxt += 1
	if nxt > MAX_SEQ:
		holes = gaps(prefix, yy, limit=1, used=used)
		if not holes:
			frappe.throw(_("Every number from 001 to {0} is used for 20{1}.").format(MAX_SEQ, yy))
		return holes[0]
	frappe.db.sql("UPDATE `tabSeries` SET `current`=%s WHERE `name`=%s", (nxt, key))
	return nxt


def allocate(sex, birth_date=None):
	"""The next number for an animal of this sex born on this date.

	Claims it from the counter, so calling this twice in one request gives two
	different numbers even before either animal is saved — which is what twins
	need.
	"""
	prefix = prefix_for_sex(sex)
	yy = year_of(birth_date)
	return format_id(prefix, claim(prefix, yy), yy)


def assert_assignable(animal_id, sex, current=None):
	"""Throw unless this number can be given to this animal.

	Every message names what to do next — a farm worker correcting a number
	needs the free ones, not 'Validation Error'.
	"""
	got = parse(animal_id)
	if not got:
		frappe.throw(_("{0} is not an animal number. They look like A013/26 — "
		               "a letter, three digits, a slash, and the year of birth.").format(animal_id))

	prefix = prefix_for_sex(sex)
	if got["prefix"] != prefix:
		frappe.throw(_("{0} is numbered {1}, but {2} animals are numbered {3}.").format(
			animal_id, got["prefix"], (sex or "").lower(), prefix))

	this_year = getdate(today()).year
	if got["year"] > this_year:
		frappe.throw(_("{0} has not happened yet — an animal cannot be born in the future.").format(
			got["year"]))

	if got["seq"] < 1:
		frappe.throw(_("An animal's number starts at 001."))

	if current and got["id"] == (current or "").strip().upper():
		return got

	if frappe.db.exists("Animal", got["id"]):
		free = describe_gaps(got["prefix"], got["yy"])
		owner = frappe.db.get_value("Animal", got["id"], "burn_name") or got["id"]
		if free:
			frappe.throw(_("{0} already belongs to {1}. Free in 20{2}: {3}.").format(
				got["id"], owner, "{:02d}".format(got["yy"]), free))
		frappe.throw(_("{0} already belongs to {1}. Every number below it is used in 20{2}.").format(
			got["id"], owner, "{:02d}".format(got["yy"])))

	return got


def holder(number, exclude=None):
	"""The animal that already holds this number, as (name, burn_name), or None.

	Looks at the record name AND at Animal.book_number: thirteen older animals
	carry a register number in book_number that differs from their name, and a
	new calf must not be given one of those either.
	"""
	rows = frappe.get_all(
		"Animal",
		or_filters=[["name", "=", number], ["book_number", "=", number]],
		fields=["name", "burn_name"],
		limit_page_length=0,
	)
	for r in rows:
		if r.name != exclude:
			return r.name, (r.burn_name or r.name)
	return None


def validate_typed(raw, sex, birth_date, reserved=()):
	"""The tidy, checked number for a calf whose number somebody typed.

	Upper-cased, O read as 0, padded to three digits. Throws unless it has the
	farm's shape, the right letter for the sex, the birth year's two digits, and
	nobody (in the register or in `reserved`, the other calves of this same
	calving) holds it already.
	"""
	typed = (raw or "").strip()
	# "A63/26" is a short sequence, not a different number: pad it.
	m = re.match(r"^([A-Za-z])\s*([O0-9]{1,3})\s*[/\\]\s*(\d{2})$", typed, re.I)
	if m:
		typed = "{}{}/{}".format(m.group(1), m.group(2).upper().replace("O", "0").zfill(3), m.group(3))
	number = tidy(typed).upper()
	got = parse(number)
	if not got:
		frappe.throw(_("{0} is not a book number. They look like A063/26 - A for a heifer or "
		               "B for a bull, three digits, a slash, and the two digits of the birth year.").format(raw))
	prefix = prefix_for_sex(sex)
	if got["prefix"] != prefix:
		frappe.throw(_("{0} starts with {1}, but a {2} calf is numbered {3}.").format(
			number, got["prefix"], (sex or "").lower(), prefix))
	yy = year_of(birth_date)
	if got["yy"] != yy:
		frappe.throw(_("{0} ends /{1}, but this calf is born in 20{2}.").format(
			number, "{:02d}".format(got["yy"]), "{:02d}".format(yy)))
	if got["seq"] < 1:
		frappe.throw(_("A book number starts at 001."))
	if number in reserved:
		frappe.throw(_("{0} is typed for two calves of this calving.").format(number))
	held = holder(number)
	if held:
		frappe.throw(_("{0} already belongs to {1} ({2}). Pick another number.").format(
			number, held[1], held[0]))
	return number


def suggest(sex, birth_date=None, count=1):
	"""The next `count` consecutive numbers for this sex and birth year.

	Read-only: nothing is claimed, so asking again gives the same answer until a
	calf is saved. Steps past anything taken, in the register or as a book number.
	"""
	prefix = prefix_for_sex(sex)
	yy = year_of(birth_date)
	used = set(taken(prefix, yy))
	seq = next_free(prefix, yy, used=used)
	out = []
	while len(out) < max(1, min(int(count or 1), 20)) and seq <= MAX_SEQ:
		number = format_id(prefix, seq, yy)
		if number not in used and not holder(number):
			out.append(number)
		seq += 1
	return out
