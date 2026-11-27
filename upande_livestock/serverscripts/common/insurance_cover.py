# Copyright (c) 2026, Upande and contributors
# For license information, please see license.txt

"""Entering, editing and reading an animal's insurance cover, through Upande Asset.

The desk's "Add insurance details" form and the Insurance page both land here.
Nothing is invented: a cover is an Upande Asset **Insurance Policy** whose
`insured_assets` rows are the animals' Assets (one policy may carry many
animals), created and submitted under the signed-in user's own permissions so
Upande Asset's validation (overlap, duplicate number, Insurance Required flag,
cost centres, pro-rata status) all apply. The policy document is a PRIVATE File
attached to that Insurance Policy.

Who may WRITE: COVER_ROLES — the Livestock Accountant (and System Manager).
Everyone who may read Animals may READ cover (the Insurance page, "View", the
policy document); only the cover roles see or pass the add/edit actions.
Insurance Policy's DocPerms belong to Accounts, so after the gate the work runs
privileged; Upande Asset's own validation still applies.
"""

import base64

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate, today

from upande_livestock.serverscripts.common import asset_cover

ALLOWED_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".webp")
MAX_BYTES = 8 * 1024 * 1024
OPEN_CLAIM = ("Draft", "Recorded", "Under Assessment", "Approved", "Partly Settled")
SETTLED_CLAIM = ("Settled", "Closed")
RETIRED = ("Dead", "Deceased", "Sold", "Culled", "Disposed", "Transferred Out")
CULLED_HERD = "Culled"


def is_retired(a):
	"""Off the farm: disabled, any status but Active, or sitting in the Culled herd."""
	return bool(a.disabled or (a.status or "Active") != "Active" or a.status in RETIRED
	            or a.current_herd == CULLED_HERD)


COVER_ROLES = ("Livestock Accountant", "System Manager")
DOC_ENDPOINT = "/api/method/upande_livestock.serverscripts.animals.policy_document"


def can_cover():
	return bool(set(frappe.get_roles()) & set(COVER_ROLES)) or frappe.session.user == "Administrator"


def guard_cover():
	if not can_cover():
		frappe.throw(_("Only the Livestock Accountant can enter or change insurance cover."),
		             frappe.PermissionError)


def guard_view():
	"""Reading cover: anyone who may read Animals, and the cover roles."""
	if not (can_cover() or frappe.has_permission("Animal", "read")):
		frappe.throw(_("You are not permitted to read Animal."), frappe.PermissionError)




# ── reading ────────────────────────────────────────────────────────────────

def latest_document(policy):
	"""The newest file attached to the policy, or None."""
	if not policy:
		return None
	f = frappe.get_all("File", filters={"attached_to_doctype": "Insurance Policy", "attached_to_name": policy,
	                                    "is_folder": 0},
	                   fields=["name", "file_name", "file_url", "is_private"], order_by="creation desc", limit=1)
	return _doc_dict(f[0]) if f else None


def _doc_dict(f):
	name = f.file_name or ""
	return {"name": name, "id": f.name,
	        "url": f"{DOC_ENDPOINT}?file={f.name}", "private": bool(f.is_private),
	        "kind": "pdf" if name.lower().endswith(".pdf") else "image"}


def policy_details(policy, asset=None):
	p = frappe.db.get_value("Insurance Policy", policy,
	                        ["name", "policy_number", "insurer", "insurer_name", "policy_type", "start_date",
	                         "end_date", "status", "basic_premium", "levies", "total_premium", "excess_value",
	                         "cover_description", "purchase_invoice", "company", "docstatus"], as_dict=True)
	if not p:
		return None
	rows = frappe.get_all("Insurance Policy Asset", filters={"parent": policy, "parenttype": "Insurance Policy",
	                                                         "row_status": "Active"}, fields=["asset", "sum_insured"])
	mine = next((r for r in rows if r.asset == asset), None)
	return {
		"policy": p.name, "policyNumber": p.policy_number, "insurer": p.insurer_name or p.insurer,
		"policyType": p.policy_type, "start": str(p.start_date), "end": str(p.end_date), "status": p.status,
		"sumInsured": flt(mine.sum_insured) if mine else None,
		"premium": flt(p.basic_premium), "levies": flt(p.levies), "totalPremium": flt(p.total_premium),
		"deductible": flt(p.excess_value), "notes": p.cover_description or "",
		"premiumLocked": bool(p.purchase_invoice), "animalsOnPolicy": len(rows),
		"document": latest_document(p.name),
	}


def form_for(animal):
	"""What the modal needs: choices, and the current cover when there is one."""
	guard_view()
	asset = frappe.db.get_value("Animal", animal, "asset_link")
	cover = asset_cover.cover_for_asset(asset) if asset else None
	current = None
	if cover and cover.get("policy") and cover["state"] in ("insured", "expiring", "expired"):
		current = policy_details(cover["policy"], asset)
	return {
		"available": asset_cover.available(), "asset": asset, "state": (cover or {}).get("state", "no_asset"),
		"current": current, "policyTypes": policy_types(), "defaultType": default_type(),
		"insurers": insurers(),
	}


def policy_types():
	return frappe.get_all("Insurance Policy Type", filters={"enabled": 1}, pluck="name", order_by="name") \
		if frappe.db.exists("DocType", "Insurance Policy Type") else []


def default_type():
	types = policy_types()
	for want in ("Livestock", "Miscellaneous"):
		if want in types:
			return want
	return types[0] if types else None


def insurers():
	"""Suppliers already used as an insurer, plus any in an insurance-like group."""
	names = set(frappe.db.sql_list("select distinct insurer from `tabInsurance Policy` where ifnull(insurer,'')!=''"))
	names |= set(frappe.get_all("Supplier", filters={"supplier_group": ["like", "%Insur%"], "disabled": 0}, pluck="name"))
	return sorted(names)


def resolve_insurer(name):
	name = (name or "").strip()
	if not name:
		frappe.throw(_("Enter the insurer."))
	hit = frappe.db.get_value("Supplier", name, "name") or frappe.db.get_value("Supplier", {"supplier_name": name}, "name")
	if hit:
		return hit
	group = (frappe.db.get_value("Supplier Group", {"name": ["like", "%Insur%"], "is_group": 0}, "name")
	         or frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"))
	sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": name, "supplier_group": group,
	                      "supplier_type": "Company"})
	sup.insert(ignore_permissions=True)
	return sup.name


# ── writing ────────────────────────────────────────────────────────────────

def attach_document(policy, file):
	"""Attach {name, content(base64)} to the policy as a private File."""
	if not file or not file.get("content"):
		return None
	name = frappe.utils.cstr(file.get("name") or "policy.pdf").replace("/", "_").replace("\\", "_")
	if not name.lower().endswith(ALLOWED_EXT):
		frappe.throw(_("The policy document must be a PDF or an image (png, jpg, webp)."))
	content = file["content"]
	if "," in content[:80]:
		content = content.split(",", 1)[1]
	try:
		raw = base64.b64decode(content, validate=False)
	except Exception:
		frappe.throw(_("The policy document could not be read."))
	if not raw or len(raw) > MAX_BYTES:
		frappe.throw(_("The policy document must be under 8 MB."))
	doc = frappe.get_doc({"doctype": "File", "file_name": name, "attached_to_doctype": "Insurance Policy",
	                      "attached_to_name": policy, "is_private": 1, "content": raw})
	doc.insert(ignore_permissions=True)
	return _doc_dict(doc)


def _assets(animals):
	out, company = [], None
	for a in animals:
		asset = frappe.db.get_value("Animal", a, "asset_link")
		if not asset:
			frappe.throw(_("{0} is not on the fixed-asset register, so she cannot be insured.").format(a))
		c = frappe.db.get_value("Asset", asset, "company")
		if company and c != company:
			frappe.throw(_("These animals belong to different companies; insure them on separate policies."))
		company = c
		out.append(asset)
	return out, company


def _dates(d):
	start, end = d.get("start"), d.get("end")
	if not start or not end:
		frappe.throw(_("Enter the cover start and end dates."))
	if getdate(end) <= getdate(start):
		frappe.throw(_("The cover must end after it starts."))
	return start, end


def create_cover(animals, d, file=None):
	"""One new submitted Insurance Policy covering `animals`."""
	guard_cover()
	if not asset_cover.available():
		frappe.throw(_("Upande Asset's insurance is not installed on this site."))
	animals = [a for a in dict.fromkeys(animals or []) if a]
	if not animals:
		frappe.throw(_("Choose the animals to insure."))
	for a in animals:
		if not frappe.db.exists("Animal", a):
			frappe.throw(_("{0} is not an animal on this farm.").format(a))
		if asset_cover.cover_for_animal(a)["state"] in ("insured", "expiring"):
			frappe.throw(_("{0} is already under cover.").format(a))
	assets, company = _assets(animals)
	start, end = _dates(d)
	if not (d.get("policy_number") or "").strip():
		frappe.throw(_("Enter the policy number."))
	insurer = resolve_insurer(d.get("insurer"))
	ptype = d.get("policy_type") or default_type()
	from upande_asset.upande_asset.insurance.utils import get_asset_book_value

	rows = []
	for asset in assets:
		if frappe.get_meta("Asset").has_field("insurance_required") and not frappe.db.get_value(
				"Asset", asset, "insurance_required"):
			frappe.db.set_value("Asset", asset, "insurance_required", 1)
		rows.append({"asset": asset, "sum_insured": flt(d.get("sum_insured")) or flt(get_asset_book_value(asset))})
	ded = flt(d.get("deductible"))
	doc = frappe.get_doc({
		"doctype": "Insurance Policy", "company": company, "policy_number": d["policy_number"].strip(),
		"policy_type": ptype, "insurance_for": "Assets", "insurer": insurer, "start_date": start, "end_date": end,
		"basic_premium": flt(d.get("premium")), "cover_description": d.get("notes") or None,
		"excess_type": "Fixed" if ded else None, "excess_value": ded or 0, "insured_assets": rows,
	})
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	document = attach_document(doc.name, file)
	return {"policy": doc.name, "assets": assets, "document": document}


def update_cover(policy, animal, d, file=None):
	"""Change the cover details of the policy that carries `animal`."""
	guard_cover()
	asset = frappe.db.get_value("Animal", animal, "asset_link")
	doc = frappe.get_doc("Insurance Policy", policy)
	row = next((r for r in doc.insured_assets if r.asset == asset and r.row_status == "Active"), None)
	if not asset or not row:
		frappe.throw(_("{0} is not on policy {1}.").format(animal, policy))
	doc.flags.ignore_permissions = True
	if d.get("policy_number") is not None:
		doc.policy_number = (d["policy_number"] or "").strip() or doc.policy_number
	if d.get("insurer"):
		doc.insurer = resolve_insurer(d["insurer"])
		doc.insurer_name = None
	if d.get("start") or d.get("end"):
		start, end = d.get("start") or doc.start_date, d.get("end") or doc.end_date
		_dates({"start": start, "end": end})
		doc.start_date, doc.end_date = start, end
	if d.get("policy_type"):
		doc.policy_type = d["policy_type"]
	if d.get("premium") not in (None, "") and not doc.purchase_invoice:
		doc.basic_premium = flt(d["premium"])
	if d.get("deductible") not in (None, ""):
		ded = flt(d["deductible"])
		doc.excess_type = "Fixed" if ded else None
		doc.excess_value = ded
	if d.get("notes") is not None:
		doc.cover_description = d["notes"] or None
	if d.get("sum_insured") not in (None, ""):
		row.sum_insured = flt(d["sum_insured"])
	doc.flags.ignore_validate_update_after_submit = True
	doc.save()
	from upande_asset.upande_asset.doctype.insurance_policy.insurance_policy import refresh_status

	refresh_status(doc.name)
	document = attach_document(doc.name, file) or latest_document(doc.name)
	return {"policy": doc.name, "document": document}


# ── the Insurance page ─────────────────────────────────────────────────────

def _state(end, start, threshold):
	left = date_diff(getdate(end), getdate(today()))
	if left < 0:
		return "expired", left
	if getdate(start) > getdate(today()):
		return "none", left
	return ("expiring" if left <= threshold else "insured"), left


def overview():
	"""Stats and one row per live animal (and any animal with a claim)."""
	guard_view()
	if not asset_cover.available():
		return {"available": False, "stats": {}, "rows": []}
	from upande_asset.upande_asset.insurance.utils import get_expiring_threshold

	threshold = get_expiring_threshold()
	animals = frappe.get_all("Animal", fields=["name", "burn_name", "sex", "current_herd", "status", "disabled",
	                                           "asset_link"], order_by="name asc", limit_page_length=0)
	assets = [a.asset_link for a in animals if a.asset_link]
	cover, claims = {}, {}
	if assets:
		for r in frappe.db.sql("""select r.asset, r.sum_insured, p.name policy, p.policy_number, p.insurer,
				p.insurer_name, p.start_date, p.end_date, p.total_premium
			from `tabInsurance Policy Asset` r join `tabInsurance Policy` p on p.name = r.parent
			where r.parenttype = 'Insurance Policy' and r.asset in %(a)s and r.row_status = 'Active'
				and p.docstatus = 1 and p.status != 'Cancelled'""", {"a": assets}, as_dict=True):
			best = cover.get(r.asset)
			if not best or getdate(r.end_date) > getdate(best.end_date):
				cover[r.asset] = r
		for c in frappe.get_all("Insurance Claim", filters={"asset": ["in", assets], "docstatus": ["<", 2]},
		                        fields=["asset", "status", "amount_claimed", "amount_approved", "amount_received"]):
			if c.status == "Cancelled":
				continue
			claims.setdefault(c.asset, []).append(c)
	docs = {}
	for f in frappe.get_all("File", filters={"attached_to_doctype": "Insurance Policy",
	                                         "attached_to_name": ["in", list({c.policy for c in cover.values()}) or [""]],
	                                         "is_folder": 0},
	                        fields=["name", "attached_to_name", "file_name", "file_url", "is_private"], order_by="creation asc"):
		docs[f.attached_to_name] = _doc_dict(f)  # newest wins
	rows, policies = [], {}
	for a in animals:
		retired = is_retired(a)
		mine = claims.get(a.asset_link, [])
		if retired and not mine and a.asset_link not in cover:
			continue
		row = {"id": a.name, "name": a.burn_name or a.name, "sex": a.sex, "herd": a.current_herd or "no herd",
		       "retired": retired, "asset": a.asset_link, "state": "no_asset" if not a.asset_link else "none",
		       "policy": None, "policyNumber": None, "insurer": None, "start": None, "end": None,
		       "daysLeft": None, "sumInsured": None, "document": None,
		       "claims": len(mine), "claimedAmount": sum(flt(c.amount_claimed) for c in mine)}
		c = cover.get(a.asset_link)
		if c:
			state, left = _state(c.end_date, c.start_date, threshold)
			if state != "none":
				row.update({"state": state, "policy": c.policy, "policyNumber": c.policy_number,
				            "insurer": c.insurer_name or c.insurer, "start": str(c.start_date),
				            "end": str(c.end_date), "daysLeft": left, "sumInsured": flt(c.sum_insured),
				            "document": docs.get(c.policy)})
				if state in ("insured", "expiring") and not retired:
					policies[c.policy] = flt(c.total_premium)
		rows.append(row)
	live = [r for r in rows if not r["retired"]]
	allc = [c for v in claims.values() for c in v]
	stats = {
		"insured": sum(1 for r in live if r["state"] in ("insured", "expiring")),
		"notInsured": sum(1 for r in live if r["state"] in ("none", "expired")),
		"noAsset": sum(1 for r in live if r["state"] == "no_asset"),
		"expiring": sum(1 for r in live if r["state"] == "expiring"),
		"claimsOpen": sum(1 for c in allc if c.status in OPEN_CLAIM),
		"claimsSettled": sum(1 for c in allc if c.status in SETTLED_CLAIM),
		"claimedAmount": sum(flt(c.amount_claimed) for c in allc),
		"receivedAmount": sum(flt(c.amount_received) for c in allc),
		"premiums": sum(policies.values()),
		"policies": len(policies),
		"expiringDays": threshold,
	}
	return {"available": True, "stats": stats, "rows": rows}
