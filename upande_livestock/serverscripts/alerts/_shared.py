"""The alert kinds, named once — and what each one is about.

`raise_alerts` and `tasks` write them, `open_alerts` counts them and
`common/notifications` decides who hears about them, so none of those owns the
list. A kind added in one place and not the other is a silently uncounted alert.

CATEGORY_OF_KIND is the notifications page's taxonomy. It lives here, beside the
kinds, rather than on a column of its own on `Notification Log`: the category is
a property of the KIND, so copying it onto every delivered row would be a second
place for it to be wrong. `Notification Log.type` could not have carried it in
any case — that field is a fixed Frappe enum (Alert / Share / Assignment /
Mention / Energy Point) and "movement" is not one of its values.
"""

#: Movement and culling — an animal is in the wrong place, or has outstayed
#: its window (a calf due to come off her dam included).
MOVEMENT_KINDS = ("Bull Cull Due", "Move Due", "Move Overdue", "Calf Separation Due")

#: The breeding calendar — something is due, overdue, or has stalled. "Records
#: Need Backdating" is the farm-wide daily digest (no animal) of animals whose
#: herd their breeding records do not support (common/needs_backdating.py).
BREEDING_KINDS = (
	"Cow Open Too Long",
	"Calving Due",
	"Pregnancy Check Overdue",
	"Records Need Backdating",
	"Inbreeding Risk",
)

#: The store. These are the only kinds that are NOT about an animal — a
#: concentrate running out is about a feed and about the whole farm, so they
#: carry `item` instead of `animal` and are deduplicated on it.
#: "Feed Session Due" is about a herd: it was fed half a day and the second
#: session is owed (feeding/_sessions.py raises and settles it, not the sweep).
FEED_KINDS = ("Concentrate Low", "Concentrate Out", "Feed Session Due")

#: Weighing and the weight ladder — an animal is overdue for the scale, has
#: outgrown its band, or is heavy enough to leave the farm.
WEIGHT_KINDS = ("Weighing Overdue", "Weight Band Move Due", "Ready for Exit")

KINDS = MOVEMENT_KINDS + BREEDING_KINDS + FEED_KINDS + WEIGHT_KINDS

CATEGORIES = ("movement", "breeding", "feed", "weight")

CATEGORY_OF_KIND = {
	**{k: "movement" for k in MOVEMENT_KINDS},
	**{k: "breeding" for k in BREEDING_KINDS},
	**{k: "feed" for k in FEED_KINDS},
	**{k: "weight" for k in WEIGHT_KINDS},
}


def kinds_in_category(category):
	"""The kinds filed under `category`, or () for an unknown one.

	Returning empty rather than raising: a stale category in a bookmarked URL
	should show an empty list, not a 500.
	"""
	return tuple(k for k in KINDS if CATEGORY_OF_KIND.get(k) == category)
