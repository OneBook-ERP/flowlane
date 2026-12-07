"""Requirement register rules (standard §3 §7, §4, §6): naming, element sync, ISO 29148 checklist, effort share,
senior approval with the T3 rule (R75)."""

import json
import re

import frappe
from frappe.utils import now_datetime

from flowlane.intel.register import fixtypes, ids

REQUIREMENT, GAP = "Intel Requirement", "Intel Gap"
SENIOR_ROLE = "Intel Senior Consultant"
PURGE_FLAG = "intel_register_purge"
APPROVAL_FIELDS = ("fix_type", "tier", "size", "business_reason")
# set only by approve_gap (C1): never accepted from a form, REST or a classic save
APPROVAL_ONLY = ("approval_status", "approved_by", "approved_on", "approval_comment")
# never change once set (I7): IDs are never reused and a G-ID belongs to one requirement
GAP_IMMUTABLE = ("gap_id", "requirement")
REQ_IMMUTABLE = ("company", "cycle", "client_code", "seq")
MIGRATING_FLAG = "intel_register_migrating"
# what no save endpoint accepts for a gap (the classic gap API and the register API alike)
GAP_SERVER_FIELDS = APPROVAL_ONLY + GAP_IMMUTABLE + ("legacy", "proposed_fix_type", "proposal_basis")
LIVE_STATUSES = ("Open", "Built", "Verified")
OPEN_DISPOSITIONS = ("Config", "Gap")
MUST_SHARE_LIMIT = 60
VAGUE = (
	"fast", "quick", "quickly", "easy", "easily", "user-friendly", "user friendly", "flexible", "simple", "simply",
	"efficient", "intuitive", "seamless", "robust", "as appropriate", "as needed", "etc", "and so on", "better", "optimal",
)
VERBS = (
	"add", "approve", "assign", "block", "book", "calculate", "change", "check", "close", "create", "delete", "edit",
	"email", "enter", "export", "fill", "import", "issue", "link", "make", "notify", "pay", "post", "print", "raise",
	"receive", "record", "reject", "release", "remind", "report", "review", "save", "see", "send", "set", "ship", "show",
	"sign", "submit", "track", "update", "upload", "validate", "view",
)


# ---------------------------------------------------------------- Intel Requirement controller


def name_requirement(doc) -> None:
	m = frappe.db.get_value("Flowlane Process Map", doc.process_map, ["intel_cycle", "intel_company"], as_dict=True)
	if not m or not m.intel_cycle:
		frappe.throw(frappe._("{0} is not a Process Intel design").format(doc.process_map))
	doc.cycle, doc.company = m.intel_cycle, m.intel_company
	doc.client_code = ids.client_code(m.intel_company)
	doc.req_id, doc.seq = ids.next_requirement_id(doc.client_code, doc.cycle)
	doc.name = doc.req_id


def validate_requirement(doc) -> None:
	doc.story = (doc.story or "").strip()
	if not doc.story:
		frappe.throw(frappe._("The story is required"))
	if doc.map_step:
		step = frappe.db.get_value("Flowlane Map Step", doc.map_step, ["process_map", "lane_role", "intel_step_code"], as_dict=True)
		if not step or step.process_map != doc.process_map:
			frappe.throw(frappe._("Step {0} does not belong to this map").format(doc.map_step))
		doc.lane, doc.step_code = step.lane_role, step.intel_step_code
	else:
		doc.lane = None
	if doc.disposition == "Rejected" and not (doc.reject_reason or "").strip():
		frappe.throw(frappe._("Say why the requirement is rejected"))
	before = doc.get_doc_before_save()
	if not _bypass():  # ID counters move only in ids.next_gap_id / acceptance.tests.next_test_id (row-locked)
		doc.last_gap_no = before.last_gap_no if before else 0
		doc.last_test_letter = before.last_test_letter if before else None
	if before and (before.process_map, before.req_id) != (doc.process_map, doc.req_id):
		frappe.throw(frappe._("A requirement keeps its design and ID"))
	if before and not _bypass():
		changed = [f for f in REQ_IMMUTABLE if (before.get(f) or None) != (doc.get(f) or None)]
		if changed:
			frappe.throw(frappe._("{0} of a requirement cannot change once set").format(", ".join(changed)))
	if before and doc.map_step != before.map_step:
		_sync_elements(doc)
	if doc.disposition == "Rejected" and (not before or before.disposition != "Rejected"):
		_withdraw_elements(doc)


def _bypass() -> bool:
	return bool(frappe.flags.get(PURGE_FLAG) or frappe.flags.get(MIGRATING_FLAG))


def _withdraw_elements(doc) -> None:
	"""A rejected requirement keeps no live element: they would still need approval and be signed in stage B."""
	for name in frappe.get_all(GAP, filters={"requirement": doc.name, "status": ["in", LIVE_STATUSES]}, pluck="name"):
		frappe.db.set_value(GAP, name, "status", "Withdrawn")


def _sync_elements(doc) -> None:
	for name in frappe.get_all(GAP, filters={"requirement": doc.name, "legacy": 0}, pluck="name"):
		frappe.db.set_value(GAP, name, "map_step", doc.map_step)


# ---------------------------------------------------------------- Intel Gap (gap element) controller


def guard_element(doc) -> None:
	"""Every Intel Gap save (form, REST, classic API, register API): approval fields move only through approve_gap
	(C1), IDs, the requirement and the legacy flag never change once set (I7), a withdrawn element stays withdrawn."""
	before = doc.get_doc_before_save()
	bypass = _bypass()
	if not doc.flags.get("via_approval") and not bypass:
		if before is None:
			if (doc.approval_status or "Proposed") != "Proposed" or doc.approved_by or doc.approved_on:
				frappe.throw(frappe._("A new gap element starts as Proposed: only a senior consultant's approval changes it"), frappe.PermissionError)
		elif any((before.get(f) or None) != (doc.get(f) or None) for f in APPROVAL_ONLY):
			frappe.throw(frappe._("Approval is set only through Approve / Return by a senior consultant"), frappe.PermissionError)
	if not before and not bypass and doc.requirement:
		# an insert never brings its own G-ID or legacy flag (REST): the ID comes from the requirement's counter
		doc.gap_id, doc.legacy = None, 0
	if not before or bypass:
		return
	changed = [f for f in GAP_IMMUTABLE if before.get(f) and before.get(f) != doc.get(f)]
	if changed:
		frappe.throw(frappe._("{0} of a gap element cannot change once set").format(", ".join(changed)))
	# a row from before the register becomes legacy on its first save; nothing else moves the flag
	if (before.legacy or 0) != (doc.legacy or 0) and not (doc.legacy and not doc.requirement and not before.requirement):
		frappe.throw(frappe._("The legacy flag of a gap cannot change"))
	if before.status == "Withdrawn" and doc.status != "Withdrawn":
		frappe.throw(frappe._("A withdrawn gap element stays withdrawn: add a new element instead"))


def validate_element(doc) -> None:
	"""A register element (has `requirement`): IDs, step and legacy gap type in sync, tier within the fix type, approval
	reset when what was approved changes. Legacy rows keep their four snapshot fields as migrated."""
	if not doc.requirement:
		return
	req = frappe.db.get_value(REQUIREMENT, doc.requirement, ["process_map", "map_step", "story"], as_dict=True)
	if not req or req.process_map != doc.process_map:
		frappe.throw(frappe._("Requirement {0} is not part of this design").format(doc.requirement))
	if not doc.gap_id:
		doc.gap_id = ids.next_gap_id(doc.requirement)
	if doc.fix_type:
		if doc.fix_type not in fixtypes.FIX_TYPES:
			frappe.throw(frappe._("Unknown fix type {0}").format(doc.fix_type))
		doc.tier = doc.tier or fixtypes.default_tier(doc.fix_type)
		if not fixtypes.tier_allowed(doc.fix_type, doc.tier):
			frappe.throw(
				frappe._("{0} is tier {1}, not {2}").format(doc.fix_type, " or ".join(fixtypes.FIX_TYPES[doc.fix_type].tiers), doc.tier)
			)
		doc.size = doc.size or fixtypes.default_size(doc.fix_type)
	if not doc.legacy:
		doc.map_step = req.map_step
		doc.gap_type = fixtypes.LEGACY_GAP_TYPE.get(doc.fix_type) or "Other"
		doc.title = (doc.title or "").strip() or (req.story or "")[:140]
	if doc.needs and not isinstance(doc.needs, str):
		doc.needs = json.dumps(doc.needs)
	before = doc.get_doc_before_save()
	if before and before.approval_status == "Approved" and not doc.flags.get("via_approval"):
		if any((before.get(f) or None) != (doc.get(f) or None) for f in APPROVAL_FIELDS):
			doc.approval_status, doc.approved_by, doc.approved_on = "Proposed", None, None
			doc.approval_comment = None


def trash_element(doc) -> None:
	if doc.gap_id and not frappe.flags.get(PURGE_FLAG):
		frappe.throw(frappe._("Gap element {0} has an ID: withdraw it instead of deleting").format(doc.gap_id))


# ---------------------------------------------------------------- approval (R75)


def t3_problems(element, req) -> list[str]:
	"""Why a T3 element may not be approved: it needs a Must requirement and a named business reason."""
	if element.get("tier") != fixtypes.T3:
		return []
	out = []
	if req.get("moscow") != "Must":
		out.append(frappe._("{0} is T3: the requirement must be Must").format(element.get("gap_id")))
	if not ((element.get("business_reason") or "").strip() or (req.get("business_reason") or "").strip()):
		out.append(frappe._("{0} is T3: name the business reason").format(element.get("gap_id")))
	return out


def approve_gap(gap_id: str, decision: str, comment: str = "") -> dict:
	if decision not in ("Approve", "Return"):
		frappe.throw(frappe._("Decision must be Approve or Return"))
	if not {SENIOR_ROLE, "System Manager"} & set(frappe.get_roles()):
		frappe.throw(frappe._("Only an Intel Senior Consultant can approve a fix type"), frappe.PermissionError)
	name = frappe.db.get_value(GAP, {"gap_id": gap_id}) or (gap_id if frappe.db.exists(GAP, gap_id) else None)
	if not name:
		frappe.throw(frappe._("Gap element {0} not found").format(gap_id))
	frappe.db.get_value(GAP, name, "name", for_update=True)
	doc = frappe.get_doc(GAP, name)
	if not doc.requirement:
		frappe.throw(frappe._("{0} is not a register element").format(gap_id))
	if doc.status == "Withdrawn":
		frappe.throw(frappe._("{0} is withdrawn").format(doc.gap_id))
	if decision == "Approve":
		if not doc.fix_type:
			frappe.throw(frappe._("{0} has no fix type").format(doc.gap_id))
		req = frappe.db.get_value(REQUIREMENT, doc.requirement, ["moscow", "business_reason"], as_dict=True)
		problems = t3_problems(doc, req)
		if problems:
			frappe.throw("; ".join(problems))
	doc.approval_status = "Approved" if decision == "Approve" else "Returned"
	doc.approved_by, doc.approved_on = frappe.session.user, now_datetime()
	doc.approval_comment = comment or None
	from flowlane.intel.design.guard import intel_write

	doc.flags.via_approval = True  # the only path that may change the approval fields (C1)
	with intel_write():
		doc.save(ignore_permissions=True)
	return {"gap_id": doc.gap_id, "approval_status": doc.approval_status}


# ---------------------------------------------------------------- checklists (warnings, never blocks)


def quality_warnings(story: str) -> list[str]:
	"""ISO/IEEE 29148 used as a checklist: singular, verifiable, says why."""
	text = " " + re.sub(r"\s+", " ", (story or "").lower()) + " "
	out = []
	want = text.split(" i want ", 1)[1] if " i want " in text else text
	want = want.split(" so that ", 1)[0]
	joins = re.findall(r" (?:and|or) (?:to )?(\w+)", want)
	if len(joins) >= 2 or any(w in VERBS for w in joins):
		out.append("Not singular: one requirement asks for more than one thing — split it")
	vague = [w for w in VAGUE if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text)]
	if vague:
		out.append(f"Not verifiable: vague word(s) {', '.join(vague)} — say how it is measured")
	if " so that " not in text:
		out.append("No 'so that': say why the business needs it")
	return out


def effort_share(rows: list[dict]) -> dict:
	"""rows: {moscow, size | hours}; Won't rows carry no effort. Must above 60 % of effort is a warning (standard §6)."""
	hours = {"Must": 0, "Should": 0, "Could": 0}
	for r in rows:
		if r.get("moscow") not in hours:
			continue
		hours[r["moscow"]] += r["hours"] if r.get("hours") is not None else fixtypes.SIZE_HOURS.get(r.get("size") or "", 0)
	total = sum(hours.values())
	pct = lambda k: round(100 * hours[k] / total, 1) if total else 0  # noqa: E731
	must = pct("Must")
	return {
		"total_hours": total,
		"must_pct": must,
		"should_pct": pct("Should"),
		"could_pct": pct("Could"),
		"warning": f"Must is {must} % of effort (keep it at or below {MUST_SHARE_LIMIT} %)" if must > MUST_SHARE_LIMIT else None,
	}


def disposition_warnings(disposition: str, codes: list) -> list[str]:
	"""codes: [fix code] or [(code, tier)] of the requirement's live elements."""
	pairs = [(c, fixtypes.default_tier(c)) if isinstance(c, str) else tuple(c) for c in codes if c]
	out = []
	if disposition == "Fit" and any(code != "S0" for code, _ in pairs):
		out.append("Fit, but an element needs more than the standard (S0)")
	if disposition == "Config" and any(tier in ("T2", "T3") for code, tier in pairs if tier):
		out.append("Config, but an element is scripted or coded (T2 / T3): is it a Gap?")
	if disposition in OPEN_DISPOSITIONS and not pairs:
		out.append(f"{disposition} without a gap element")
	return out
