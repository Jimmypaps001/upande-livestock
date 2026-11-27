# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Who may move a cull case to where, and what each flow demands on the way.

One module owns the chain so the six endpoints cannot each decide it
differently — which is the failure mode of approvals written per screen: the
gate holds on the page somebody tested and is missing on the one they did not.

FOUR FLOWS, NOT ONE FORM WITH A TYPE. An animal leaves for one of four reasons
and they differ in who decides, what evidence is required, and what posts:

    Sale       draft -> CEO -> vet -> buyer & invoice -> paid -> delivery note
               -> CEO signs the disposal form -> posted      (see SALE_CHAIN)
    Disposal   raised -> vet -> posted          (the vet IS the decision)
    Gift       raised -> manager -> posted      (no health question)
    Mortality  recorded -> posted               (nobody decides a death)

Written as one form with a dropdown, the vet gate becomes optional on a sale
and the cause of death optional on a death. Each of those is the thing the flow
exists to enforce.
"""

import frappe
from frappe import _

SALE = "Sale"
DISPOSAL = "Disposal"
MORTALITY = "Mortality"
GIFT = "Gift"
FLOWS = (SALE, DISPOSAL, MORTALITY, GIFT)

DRAFT = "Draft"
AWAITING_CEO = "Awaiting CEO"
AWAITING_VET = "Awaiting Vet"
AWAITING_APPROVAL = "Awaiting Approval"
APPROVED = "Approved"
AWAITING_VALUE = "Awaiting CEO Value"
AWAITING_PAYMENT = "Awaiting Payment"
AWAITING_SIGNATURE = "Awaiting CEO Signature"
REJECTED = "Rejected"
POSTED = "Posted"

#: Every status a case can hold, in the order the sale chain walks them. The
#: Select options on Livestock Disposal.custom_review_status are this list.
STATUSES = (
	DRAFT, AWAITING_CEO, AWAITING_VET, AWAITING_APPROVAL, APPROVED,
	AWAITING_VALUE, AWAITING_PAYMENT, AWAITING_SIGNATURE, REJECTED, POSTED,
)

#: Statuses in which a case is still open (the board's queue).
OPEN = (
	DRAFT, AWAITING_CEO, AWAITING_VET, AWAITING_APPROVAL, APPROVED,
	AWAITING_VALUE, AWAITING_PAYMENT, AWAITING_SIGNATURE,
)

CEO_ROLE = "Livestock CEO"
ACCOUNTS_ROLES = ("Accounts Manager", "Accounts User")

#: THE SALE CHAIN, ONE PLACE. Each step is the status a sale case sits in, who
#: acts on it, the endpoint that moves it, and what it moves to. Agent code that
#: needs to branch (an insurance-claim route out of the vet's verdict, say) adds
#: or reroutes a step HERE and in `next_after_vet` -- the endpoints read their
#: next status from `step_after`, not from literals.
#:
#:   status                 actor    endpoint (serverscripts/culling/)  next
SALE_CHAIN = (
	(DRAFT,              "manager", "send_for_ceo_approval", AWAITING_CEO),
	(AWAITING_CEO,       "ceo",     "ceo_approve_cull",      AWAITING_VET),
	(AWAITING_VET,       "vet",     "vet_verdict",           AWAITING_APPROVAL),
	(AWAITING_APPROVAL,  "manager", "approve_cull",          AWAITING_VALUE),
	(AWAITING_VALUE,     "ceo",     "ceo_approve_value",     AWAITING_PAYMENT),
	(AWAITING_PAYMENT,   "manager", "generate_delivery_note", AWAITING_SIGNATURE),
	(AWAITING_SIGNATURE, "ceo",     "sign_disposal_form",    POSTED),
)

#: The animal-page trail: (label, who field, when field) on Livestock Disposal.
#: One list, read by cull_trail for the animal page and the Culling page.
TRAIL = (
	("Sent for approval", "custom_sent_by", "custom_sent_on"),
	("Approved for culling by the CEO", "custom_ceo_approved_by", "custom_ceo_approved_on"),
	("Seen by the vet", "vet", "custom_vet_on"),
	("Buyer and draft invoice agreed", "custom_approved_by", "custom_approved_on"),
	("Sale value approved by the CEO", "custom_value_approved_by", "custom_value_approved_on"),
	("Disposal form signed by the CEO", "custom_ceo_signed_by", "custom_ceo_signed_on"),
)


def step_after(flow: str, status: str):
	"""The status a case moves to when its current step is done, or None.

	Only the Sale flow is a chain so far; the other flows keep their short
	routes in FIRST_GATE / next_after_vet.
	"""
	if flow == SALE:
		for here, _actor, _endpoint, nxt in SALE_CHAIN:
			if here == status:
				return nxt
	return None

#: Where a freshly raised case of each flow starts waiting.
FIRST_GATE = {
	SALE: DRAFT,  # a sale is raised as a draft, then sent to the CEO with others
	DISPOSAL: AWAITING_VET,
	GIFT: AWAITING_APPROVAL,
	MORTALITY: APPROVED,  # nobody approves a death; it is recorded, then posted
}

#: What each flow turns into on the Animal, and on the books.
TERMINAL_STATUS = {SALE: "Sold", DISPOSAL: "Culled", MORTALITY: "Dead", GIFT: "Transferred Out"}

#: The herd every departed animal ends up in. Her record stays readable; only
#: the head count and the feed run stop seeing her.
CULL_HERD = "Culled"

VET_ROLE = "Livestock Vet"
MANAGER_ROLE = "Livestock Manager"


def assert_flow(flow: str) -> str:
	if flow not in FLOWS:
		frappe.throw(_("{0} is not a cull flow. It is one of: {1}.").format(
			flow or "Nothing", ", ".join(FLOWS)))
	return flow


def _has(role: str) -> bool:
	roles = set(frappe.get_roles())
	return role in roles or "System Manager" in roles or "Administrator" in roles


def assert_vet() -> None:
	if not _has(VET_ROLE):
		frappe.throw(
			_("Only a {0} can record a veterinary verdict. Selling or disposing of an "
			  "animal on a health judgement nobody qualified made is the thing this "
			  "gate exists to stop.").format(VET_ROLE),
			frappe.PermissionError,
		)


def assert_ceo() -> None:
	if not _has(CEO_ROLE):
		frappe.throw(
			_("Only the {0} can approve an animal for culling or sign its disposal form.").format(CEO_ROLE),
			frappe.PermissionError,
		)


def assert_manager() -> None:
	if not _has(MANAGER_ROLE):
		frappe.throw(
			_("Only a {0} can approve an animal leaving the farm.").format(MANAGER_ROLE),
			frappe.PermissionError,
		)


def assert_may_post(flow: str) -> None:
	"""Who is allowed to execute a departure.

	A DEATH IS NOT AN APPROVAL. Three of the flows are the farm choosing to lose
	an animal, and a manager signs for those. A death has already happened, and
	asking a manager to agree to it is asking him to approve the weather.

	On a site with the shipped permissions this changes nothing: raising a
	Livestock Disposal at all is management-only, so the only people who reach
	this are managers anyway. It is here because that is a permission decision,
	not a rule of the flow — a farm that lets its head herdsman record deaths
	gets the right behaviour by granting him the DocType, with no code change
	and no manager standing between a dead cow and her herd.
	"""
	if flow != MORTALITY:
		assert_manager()


def assert_at(doc, expected, what: str) -> None:
	"""Refuse to act on a case that is not waiting for this.

	Named in the message, because "invalid state" tells the operator nothing
	they can do. A case that has already been posted, or refused, or is still
	waiting on the vet, each needs a different next step.
	"""
	status = doc.get("custom_review_status") or DRAFT
	if status in expected:
		return
	if status == POSTED:
		frappe.throw(_("{0} has already left the farm — this case is closed.").format(doc.animal))
	if status == REJECTED:
		frappe.throw(_("This case was refused. Raise a new one rather than reviving it."))
	frappe.throw(
		_("This case is {0}, so it cannot be {1} yet.").format(status.lower(), what)
	)


def next_after_vet(flow: str, verdict: str) -> str:
	"""Where a case goes once the vet has seen her.

	A disposal IS the vet's call, so a recommendation to dispose needs nobody
	else; a sale still has to clear the manager. And a vet who says she is not
	fit to sell has ended that case — the farm does not get to overrule the
	health verdict by approving anyway.
	"""
	if verdict == "Not fit for sale" and flow == SALE:
		return REJECTED
	if flow == DISPOSAL:
		return APPROVED
	# Sale: the vet comes after the CEO and before the buyer.
	return step_after(flow, AWAITING_VET) or AWAITING_APPROVAL


def after_ceo(doc) -> str:
	"""Where a sale goes once the CEO has approved it for culling.

	Normally to the vet. A case that was already seen by the vet (open before
	the CEO step existed) skips straight to the buyer.
	"""
	if doc.get("custom_vet_verdict") == "Fit for sale":
		return AWAITING_APPROVAL
	return step_after(SALE, AWAITING_CEO)


def set_cull_tag(animal: str, on: bool) -> None:
	"""The "Approved for culling" tag on the Animal. Her record, her herd and her
	status are untouched; the tag only says the CEO has agreed she may go."""
	if on:
		values = {"custom_approved_for_culling": 1, "custom_approved_for_culling_on": frappe.utils.today(),
		          "custom_approved_for_culling_by": frappe.session.user}
	else:
		values = {"custom_approved_for_culling": 0, "custom_approved_for_culling_on": None,
		          "custom_approved_for_culling_by": None}
	frappe.db.set_value("Animal", animal, values, update_modified=False)


def requires(flow: str) -> dict:
	"""What a flow cannot be posted without."""
	return {
		SALE: {"buyer": True, "price": True, "cause": False},
		DISPOSAL: {"buyer": False, "price": False, "cause": False},
		GIFT: {"buyer": False, "price": False, "cause": False},
		MORTALITY: {"buyer": False, "price": False, "cause": True},
	}[flow]


def ensure_cull_herd() -> str:
	"""The holding herd, created on first use.

	Every departed animal is moved here rather than left in her milking group.
	`current_herd` is deliberately not cleared on a disposal — the record has to
	keep saying where she was — so without a move she stays listed under
	Lactating 1 forever, and every screen that reads a herd by its animals shows
	a cow that is not on the farm.

	Its head count settles at zero on its own: live_herd_count() counts only
	animals that are still active, and everything moved here is retired within
	the same posting.
	"""
	if not frappe.db.exists("Herds", CULL_HERD):
		herd = frappe.new_doc("Herds")
		herd.herd_name = CULL_HERD
		herd.description = _(
			"Animals that have left the farm — sold, died, disposed of or gifted. "
			"Kept so their records stay readable without counting against a "
			"working herd."
		)
		herd.insert(ignore_permissions=True)
		herd.submit()
	return CULL_HERD


def assert_invoice_may_submit(invoice: str) -> None:
	"""A livestock sale's Sales Invoice is not final until the CEO approved the value.

	Called from the Sales Invoice before_submit doc event. Submitting is what
	sells the Asset and makes the invoice payable, so it waits for the CEO's
	approval of the sale value ("Approved value" on the disposal form).
	"""
	case = frappe.db.get_value(
		"Livestock Disposal", {"sales_invoice": invoice, "docstatus": 0},
		["name", "custom_cull_flow", "custom_value_approved_on", "custom_review_status"], as_dict=True)
	if case and case.custom_cull_flow == SALE and not case.custom_value_approved_on:
		frappe.throw(
			_("The sale value has not been approved by the {0}. Invoice {1} cannot be submitted until "
			  "case {2} has it.").format(CEO_ROLE, invoice, case.name),
			title=_("Waiting for the CEO"),
		)
