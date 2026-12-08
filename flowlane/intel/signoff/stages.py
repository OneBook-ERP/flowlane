"""Two-step sign-off (standard §2.4, Plan 11 Task 4): stage A = scope and standard flow (sections 0–6), signed before the
conference-room pilot; stage B = the requirement register (sections 7, 9–12), signed after it, on top of the current A
(R73). B packs are never governed (R72)."""

import json
from collections.abc import Callable

import frappe

from flowlane.intel.register import fixtypes
from flowlane.intel.register.requirement import OPEN_DISPOSITIONS, t3_problems

PACK = "Intel Signed Pack"
STAGE_SECTIONS = {"A": (0, 1, 2, 3, 4, 5, 6), "B": (7, 9, 10, 11, 12)}
# Governance measures documents against Full (signed before the two-step split) and stage A packs only (R72)
GOVERNED_STAGES = ("Full", "A")
STAGE_LABELS = {"A": "Stage A · scope & standard flow", "B": "Stage B · requirements & tests", "Full": "Full design"}


def latest_signed_a(map: str) -> frappe._dict | None:
	rows = frappe.get_all(
		PACK,
		filters={"process_map": map, "status": "Signed", "stage": "A"},
		fields=["name", "content_hash", "snapshot"],
		order_by="effective_from desc, creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def current_a_pack(map: str) -> str | None:
	"""The latest Signed A of this design, when the design still rebuilds to it (nothing in §0–6 changed since)."""
	from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, rebuild_args

	pack = latest_signed_a(map)
	if not pack:
		return None
	stored = json.loads(pack.snapshot)
	try:
		rebuilt = content_hash(build_snapshot(map, **rebuild_args(stored)))
	except Exception:
		frappe.log_error(title=f"Intel stage A rebuild failed: {map}")
		return None
	return pack.name if rebuilt == pack.content_hash else None


def current_a_hash(map: str) -> str | None:
	name = current_a_pack(map)
	return frappe.db.get_value(PACK, name, "content_hash") if name else None


def _no_current_a(map: str, a_pack: str | None = None) -> list[str]:
	if a_pack:
		return []
	if latest_signed_a(map):
		return [frappe._("Stage A changed since it was signed: re-sign A first")]
	return [frappe._("Stage A is not signed yet: sign A first")]


def _register(map: str) -> tuple[list, list]:
	reqs = frappe.get_all("Intel Requirement", filters={"process_map": map}, fields=["name", "req_id", "disposition", "moscow", "business_reason"], order_by="seq asc")
	elements = frappe.get_all(
		"Intel Gap",
		filters={"process_map": map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"]},
		fields=["gap_id", "requirement", "fix_type", "tier", "approval_status", "business_reason"],
		order_by="gap_id asc",
	)
	return reqs, elements


def _register_checks(map: str) -> list[str]:
	reqs, elements = _register(map)
	out = []
	if not reqs:
		out.append(frappe._("The register has no requirements"))
	with_elements = {e.requirement for e in elements}
	bare = [r.req_id for r in reqs if r.disposition in OPEN_DISPOSITIONS and r.name not in with_elements]
	if bare:
		out.append(frappe._("Config / Gap requirements without a gap element: {0}").format(", ".join(bare)))
	no_type = [e.gap_id for e in elements if not e.fix_type]
	if no_type:
		out.append(frappe._("Gap elements without a fix type: {0}").format(", ".join(no_type)))
	unapproved = [e.gap_id for e in elements if e.approval_status != "Approved"]
	if unapproved:
		out.append(frappe._("Gap elements not approved by a senior consultant: {0}").format(", ".join(unapproved)))
	by_name = {r.name: r for r in reqs}
	out += [p for e in elements for p in t3_problems(e, by_name.get(e.requirement) or {})]
	unfiled = frappe.get_all(
		"Intel Gap", filters={"process_map": map, "requirement": ["is", "not set"], "status": ["!=", "Withdrawn"]}, pluck="title", order_by="creation asc"
	)
	if unfiled:  # a classic gap is in no stage-A or stage-B snapshot: outside signed scope until filed (R83)
		out.append(frappe._("Gaps not filed under a requirement: {0}").format(", ".join(unfiled)))
	return out


def _acceptance_checks(map: str) -> list[str]:
	"""Plan 12 (R111): B needs a Ready test on every Must requirement and every live gap element; artefacts and UAT
	results come later, so they never block B."""
	from flowlane.intel.acceptance.completeness import stage_b_findings

	return stage_b_findings(map)


# Each check takes the map and returns blocker lines
BLOCKER_CHECKS: tuple[Callable[[str], list[str]], ...] = (_register_checks, _acceptance_checks)


def stage_a_blockers(map: str) -> list[str]:
	"""Stage A cannot be signed while the company's designs disagree on a shared setting (I1)."""
	from flowlane.intel.catalog import settings

	return settings.conflict_blockers(map)


def stage_b_blockers(map: str, a_pack: str | None | object = ...) -> list[str]:
	"""Why stage B cannot be submitted (empty = it can). `a_pack`: a current_a_pack result already computed."""
	if a_pack is ...:
		a_pack = current_a_pack(map)
	out = _no_current_a(map, a_pack)
	for check in BLOCKER_CHECKS:
		out += check(map)
	return out


def fix_type_label(code: str | None) -> str:
	return fixtypes.FIX_TYPES[code].label if code in fixtypes.FIX_TYPES else ""
