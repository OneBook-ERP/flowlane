"""Canonical, hashable snapshot of a To-Be design (pure reads; no timestamps, no clone-unstable names)."""

import hashlib
import json

import frappe

from flowlane.intel.graph import site_config

CONNECTION = "Flowlane Step Connection"
OVERALL_SECTIONS = ("steps", "connections", "rules", "roles", "gaps", "scope", "gates")
# 2: + `schema` and `step_cards` (frozen step cards, roadmap §4.8.3, R59). Stored snapshots are never rebuilt, so packs
# signed before keep their content_hash; a snapshot without `step_cards` slices and hashes exactly as schema 1.
# 3: staged (Plan 11, R71): stage A = scope, standard flow, rules, roles, step cards and business context (steps carry their
# catalog `step_code`; no gaps); stage B = the requirement register (`requirements`, `gap_elements`) on top of the signed A
# (`base_hash`). Schema 1 and 2 read only legacy gap rows (R70), so register elements never enter an old rebuild.
# 4: stage B adds `tests` (Plan 12, R110): the Ready acceptance tests as the client signs them (canonical Gherkin, test
# data; no expected chain — that is builder-only and never hashed). Stage A is unchanged apart from its `schema` value.
# 5: the OneBook Standard Catalog (Plan 13): stage A adds `catalog` (the version the design was built on); later keys
# of this schema are listed in SINCE_SCHEMA with 5. Schema 1–4 snapshots build exactly as before.
SNAPSHOT_SCHEMA = 5
# key -> first schema that emits it; Plans 12 and 13 add keys here and raise SNAPSHOT_SCHEMA
SINCE_SCHEMA = {"schema": 2, "step_cards": 2, "stage": 3, "context": 3, "base_hash": 3, "requirements": 3, "gap_elements": 3, "tests": 4, "catalog": 5, "settings": 5, "outputs": 5, "integrations": 5, "migration": 5}
STAGES = ("A", "B")
UNTIL_SCHEMA = {"gaps": 2}  # key -> last schema that emits it
AUTO = object()


# Row shapes are versioned too (I6): section -> {row key -> first schema that emits it}. A key not listed here is in
# every schema that emits its section. A later plan adding a row key lists it here with the new schema number, so a
# stored pack keeps rebuilding to its hash; test_row_shapes pins the schema-3 shapes.
ROW_SINCE = {
	"steps": {"step_code": 3},
	"requirements": dict.fromkeys(
		("req_id", "step_code", "lane", "story", "moscow", "disposition", "req_class", "business_reason", "solution_note", "reject_reason"), 3
	),
	"gap_elements": dict.fromkeys(("gap_id", "req_id", "behaviour", "fix_type", "tier", "size", "business_reason", "solution_note"), 3),
	"context": dict.fromkeys(("kind", "text", "measure", "sequence"), 3),
	"tests": dict.fromkeys(("test_id", "kind", "req_id", "gap_id", "std_id", "step_code", "title", "scenario", "test_data", "negative"), 4),
	"settings": dict.fromkeys(("setting", "chosen_value", "recommended_value", "reason"), 5),
	"outputs": dict.fromkeys(("output_type", "ref_name", "use", "step_code", "req_id"), 5),
	"integrations": dict.fromkeys(("int_id", "direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_name", "req_id", "status"), 5),
	"migration": dict.fromkeys(("entity", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method", "req_id"), 5),
}


def emits(key: str, schema: int) -> bool:
	return SINCE_SCHEMA.get(key, 1) <= schema <= UNTIL_SCHEMA.get(key, schema)


def row_keys(section: str, schema: int) -> tuple[str, ...]:
	"""The versioned keys a `section` row carries at `schema`."""
	return tuple(k for k, since in ROW_SINCE[section].items() if since <= schema)


def shape_row(section: str, row: dict, schema: int) -> dict:
	"""`row` without the versioned keys `schema` does not emit (keys outside ROW_SINCE[section] are kept)."""
	versioned = ROW_SINCE[section]
	return {k: v for k, v in row.items() if k not in versioned or versioned[k] <= schema}


def build_snapshot(
	map: str, schema: int | None = None, js_unread_reason: str | None = None, stage: str = "A", base_hash=AUTO
) -> dict:
	"""`schema=1` builds the pre-step-card shape (no `schema`, no `step_cards`): what packs signed before Plan 10 froze,
	so an unedited design still rebuilds to their hash; also enough for callers that only need the lanes. Schema 1 and 2
	ignore `stage`. Stage B's `base_hash` is the content_hash of the current signed A (`stages.current_a_pack`), or the
	given value (None: no A). `schema` defaults to the current SNAPSHOT_SCHEMA (read at call time)."""
	schema = SNAPSHOT_SCHEMA if schema is None else schema
	if stage not in STAGES:
		frappe.throw(frappe._("Stage must be A or B"))
	if schema >= 3 and stage == "B":
		return _sorted(_stage_b(map, schema, base_hash))
	m = frappe.db.get_value(
		"Flowlane Process Map", map, ["intel_cycle", "intel_company", "intel_variants"], as_dict=True
	)
	step_rows = frappe.get_all(
		"Flowlane Map Step",
		filters={"process_map": map},
		fields=["name", "step_id", "step_name", "erpnext_doctype", "intel_subtype", "lane_role", "intel_state", "intel_step_code"],
	)
	step_ids = {s.name: s.step_id for s in step_rows}
	snap = {
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"variants": sorted(json.loads(m.intel_variants or "[]")),
		"steps": [_step(s, schema) for s in step_rows],
		"connections": _connections(step_ids),
		"rules": _rules(map, step_ids),
		"roles": _roles(map),
		"scope": _scope(map),
		"gates": _gates(m.intel_cycle),
	}
	if emits("gaps", schema):
		snap["gaps"] = _gaps(map, step_ids, legacy_only=schema <= 2)
	if emits("schema", schema):
		snap["schema"] = schema
	if emits("step_cards", schema):
		snap["step_cards"] = _step_cards(m.intel_cycle, step_rows, js_unread_reason)
	if emits("stage", schema):
		snap["stage"] = "A"
	if emits("context", schema):
		snap["context"] = _context(map, schema)
	if emits("catalog", schema):
		from flowlane.intel.catalog.onebook import design_catalog

		snap["catalog"] = design_catalog(map)
	if emits("settings", schema):
		from flowlane.intel.catalog.settings import snapshot_rows

		snap["settings"] = [{k: r.get(k) for k in row_keys("settings", schema)} for r in snapshot_rows(map)]
	return _sorted(snap)


def _stage_b(map: str, schema: int, base_hash) -> dict:
	"""Stage B (§7): the requirement register as the client signs it — business content only (R72, standard §2.5)."""
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_company"], as_dict=True)
	if base_hash is AUTO:
		from flowlane.intel.signoff import stages

		base_hash = stages.current_a_hash(map)
	reqs = frappe.get_all(
		"Intel Requirement",
		filters={"process_map": map},
		fields=["name", "map_step", "req_id", "step_code", "lane", "story", "moscow", "disposition", "req_class", "business_reason", "solution_note", "reject_reason"],
	)
	# lane and step code come from the step as it is now, not as cached on the requirement row (lane owners sign)
	steps = {
		s.name: s
		for s in frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["name", "lane_role", "intel_step_code"])
	}
	for r in reqs:
		step = steps.get(r.map_step)
		r.lane, r.step_code = (step.lane_role, step.intel_step_code) if step else (None, None)
	elements = frappe.get_all(
		"Intel Gap",
		filters={"process_map": map, "requirement": ["in", [r.name for r in reqs] or [""]], "status": ["!=", "Withdrawn"]},
		fields=["gap_id", "requirement", "title", "fix_type", "tier", "size", "business_reason", "solution_note"],
	)
	snap = {"cycle": m.intel_cycle, "company": m.intel_company}
	if emits("schema", schema):
		snap["schema"] = schema
	if emits("stage", schema):
		snap["stage"] = "B"
	if emits("base_hash", schema):
		snap["base_hash"] = base_hash
	if emits("requirements", schema):
		snap["requirements"] = [{k: r.get(k) for k in row_keys("requirements", schema)} for r in reqs]
	if emits("gap_elements", schema):
		values = lambda e: {**e, "req_id": e.requirement, "behaviour": e.title}  # noqa: E731
		snap["gap_elements"] = [{k: values(e).get(k) for k in row_keys("gap_elements", schema)} for e in elements]
	if emits("tests", schema):
		snap["tests"] = _tests(map, schema)
	for key, rows in _inventories(map, schema):  # schema 5: §9–11 business fields (template_json stays builder-side)
		snap[key] = [{k: r.get(k) for k in row_keys(key, schema)} for r in rows]
	return snap


B_INVENTORIES = ("outputs", "integrations", "migration")


def _inventories(map: str, schema: int):
	from flowlane.intel.register import inventories

	readers = {"outputs": inventories.snapshot_outputs, "integrations": inventories.snapshot_integrations, "migration": inventories.snapshot_migration}
	for key in B_INVENTORIES:
		if emits(key, schema):
			yield key, readers[key](map)


def _tests(map: str, schema: int) -> list[dict]:
	"""Ready acceptance tests (Retired and Draft ones are not signed), keyed by their IDs; `expected_chain` stays out."""
	if not frappe.db.table_exists("Intel Acceptance Test"):
		return []
	rows = frappe.get_all(
		"Intel Acceptance Test",
		filters={"process_map": map, "status": "Ready"},
		fields=["test_id", "kind", "requirement", "gap", "std_test", "step_code", "title", "scenario", "test_data", "negative"],
		order_by="test_id asc",  # a stable row order: the hash never depends on insert order
	)
	gap_ids = dict(frappe.get_all("Intel Gap", filters={"name": ["in", [r.gap for r in rows if r.gap] or [""]]}, fields=["name", "gap_id"], as_list=True))
	values = lambda r: {**r, "req_id": r.requirement, "gap_id": gap_ids.get(r.gap), "std_id": r.std_test, "negative": int(r.negative or 0)}  # noqa: E731
	return [{k: values(r).get(k) for k in row_keys("tests", schema)} for r in rows]


REQUIREMENT_KEYS = tuple(ROW_SINCE["requirements"])


def _context(map: str, schema: int = SNAPSHOT_SCHEMA) -> list[dict]:
	if not frappe.db.table_exists("Intel Context Item"):
		return []
	fields = list(row_keys("context", schema))
	return [dict(r) for r in frappe.get_all("Intel Context Item", filters={"process_map": map}, fields=fields)]


def rebuild_args(stored: dict) -> dict:
	"""build_snapshot arguments that reproduce a stored snapshot from an unedited design: the schema it was built with
	and the consultant's JavaScript acknowledgement it froze (R59d); a staged snapshot also its stage (and B its base)."""
	reasons = {c.get("js_unread_ack") for c in (stored.get("step_cards") or {}).values() if c.get("js_unread_ack")}
	args = {"schema": stored.get("schema", 1), "js_unread_reason": next(iter(sorted(reasons)), None)}
	if stored.get("stage"):
		args["stage"] = stored["stage"]
	if stored.get("stage") == "B":
		args["base_hash"] = stored.get("base_hash")  # rebuild against the A it was signed on
	return args


def _step_cards(cycle: str, step_rows: list, js_unread_reason: str | None = None) -> dict:
	"""step_id -> frozen step card of every step backed by a DocType of this site (manual steps have none). Built fresh
	(never from the card cache); a card that cannot be built stops the snapshot with the reason, so an error is never
	signed (R59a)."""
	from flowlane.intel.nodes import node_id, split
	from flowlane.intel.stepcard.card import StepCardError, frozen_card, node_card

	out = {}
	for s in step_rows:
		if not s.erpnext_doctype or not frappe.db.exists("DocType", s.erpnext_doctype):
			continue
		node = s.step_id if split(s.step_id or "")[0] == s.erpnext_doctype else node_id(s.erpnext_doctype, s.intel_subtype)
		try:
			out[s.step_id] = frozen_card(node_card(cycle, node, fresh=True), js_unread_reason)
		except StepCardError:
			raise
		except Exception as e:
			frappe.log_error(title=f"Intel step card failed: {node}")
			raise StepCardError(
				frappe._("Step card for {0} could not be built ({1}); the pack was not created.").format(node, e)
			) from e
	return out


def _gates(cycle: str) -> list[dict]:
	"""Gates keyed by their natural key (settings_doctype.fieldname), never the DB name."""
	keys = {
		g.name: f"{g.settings_doctype}.{g.fieldname}"
		for g in frappe.get_all("Intel Setting Gate", fields=["name", "settings_doctype", "fieldname"])
	}
	return [
		{"gate": keys.get(g["gate"], g["gate"]), "from": g["from"], "to": g["to"], "effect": g["effect"], "open": g["open"]}
		for g in site_config.gate_states(cycle)
	]


def _step(s, schema: int = SNAPSHOT_SCHEMA) -> dict:
	"""A sub-typed step (step_id = node id "Stock Entry·Manufacture") adds `subtype`; plain steps carry no such key,
	so designs without sub-types hash exactly as before."""
	out = {
		"step_id": s.step_id,
		"name": s.step_name,
		"doctype": s.erpnext_doctype,
		"lane": s.lane_role,
		"intel_state": s.intel_state,
	}
	if s.intel_subtype:
		out["subtype"] = s.intel_subtype
	out["step_code"] = s.get("intel_step_code")
	return shape_row("steps", out, schema)


def _connections(step_ids: dict) -> list[dict]:
	"""Connections whose target step no longer exists (dangling) are skipped: a raw DB name must never enter the hash."""
	if not step_ids:
		return []
	rows = frappe.get_all(
		CONNECTION,
		filters={"parent": ["in", list(step_ids)], "parenttype": "Flowlane Map Step"},
		fields=["parent", "to_step", "label", "intel_transition", "intel_variant", "intel_state"],
	)
	kinds = _transition_kinds({r.intel_transition for r in rows if r.intel_transition})
	return [
		{
			"from": step_ids.get(r.parent),
			"to": step_ids[r.to_step],
			"kind": kinds.get(r.intel_transition),
			"transition": r.intel_transition,
			"variant": r.intel_variant,
			"intel_state": r.intel_state,
			"label": r.label,
		}
		for r in rows
		if r.to_step in step_ids
	]


def _transition_kinds(names: set) -> dict:
	if not names:
		return {}
	rows = frappe.get_all("Intel Transition", filters={"name": ["in", list(names)]}, fields=["name", "kind"])
	return {r.name: r.kind for r in rows}


def _rules(map: str, step_ids: dict) -> list[dict]:
	fields = ["map_step", "rule_type", "plain_text", "source", "machine_checkable", "rule_field", "rule_op", "rule_value", "approving_lane", "source_ref"]
	rows = frappe.get_all("Intel Rule", filters={"process_map": map}, fields=fields)
	return [_rule(r, step_ids) for r in rows]


def _rule(row, step_ids: dict) -> dict:
	out = dict(row)
	ref = out.pop("source_ref", None)  # a DB name that differs per clone: never hashed itself
	out["step_id"] = step_ids.get(out.pop("map_step"))
	state = _approval_state(out, ref)
	if state:  # freeze the approving transition's target state so later workflow edits cannot move the goalposts
		out["approval_state"] = state
	return out


def _approval_state(rule: dict, ref: str | None) -> str | None:
	"""source_ref of a Workflow rule reads `<workflow>: <state> -> <action> -> <next_state>`."""
	if rule.get("rule_type") != "Approval" or rule.get("source") != "Workflow" or not ref:
		return None
	parts = [p.strip() for p in ref.split(" -> ")]
	return parts[-1] if len(parts) == 3 and parts[-1] else None


def _roles(map: str) -> list[dict]:
	fields = ["lane", "doctype_name", "action", "frappe_roles", "users"]
	return [dict(r) for r in frappe.get_all("Intel Role Matrix Row", filters={"process_map": map}, fields=fields)]


def _gaps(map: str, step_ids: dict, legacy_only: bool = True) -> list[dict]:
	"""Schema 1/2 gaps: rows from before the register only (`legacy`, or not yet migrated: no requirement), read through
	the four fields they froze, so a register element added later never changes an old rebuild (R70)."""
	or_filters = {"legacy": 1, "requirement": ["is", "not set"]} if legacy_only else None
	rows = frappe.get_all(
		"Intel Gap", filters={"process_map": map}, or_filters=or_filters, fields=["map_step", "gap_type", "title", "acceptance_test"]
	)
	return [
		{"step_id": step_ids.get(r.map_step), "gap_type": r.gap_type, "title": r.title, "acceptance_test": r.acceptance_test}
		for r in rows
	]


def _scope(map: str) -> list[dict]:
	return [dict(r) for r in frappe.get_all("Intel Scope Item", filters={"process_map": map}, fields=["kind", "text"])]


def _sorted(snap: dict) -> dict:
	"""Order every list deterministically (by full canonical form of each row)."""
	return {k: sorted(v, key=canonical) if isinstance(v, list) and k != "variants" else v for k, v in snap.items()}


def canonical(obj) -> str:
	return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def content_hash(snap: dict) -> str:
	return hashlib.sha256(canonical(snap).encode()).hexdigest()


OVERALL = "Overall"


def lane_slices(snap: dict) -> dict[str, dict]:
	"""Per lane: its steps, outgoing connections, rules/gaps on its steps, and its role rows.

	A connection belongs to its source lane; a target-lane change re-signs via the target step row.
	Rules/gaps with no step and all scope items form the pseudo-lane "Overall" (always present, always re-signs).
	Stage B (R72): each lane holds its requirements and their elements; Overall the step-less ones and `base_hash`.
	"""
	if snap.get("stage") == "B":
		return _b_slices(snap)
	lane_of = {s["step_id"]: s["lane"] for s in snap["steps"]}
	rules = [{k: v for k, v in r.items() if k != "approval_state"} for r in snap["rules"]]  # frozen state is in content_hash, not lane hashes
	lanes = {s["lane"] for s in snap["steps"]} | {r["lane"] for r in snap["roles"] if r["lane"]}
	gaps = "gaps" in snap  # schema 1/2; stage A carries no gaps
	out = {
		lane: {
			"steps": [s for s in snap["steps"] if s["lane"] == lane],
			"connections": [c for c in snap["connections"] if lane_of.get(c["from"]) == lane],
			"rules": [r for r in rules if lane_of.get(r["step_id"]) == lane],
			**({"gaps": [g for g in snap["gaps"] if lane_of.get(g["step_id"]) == lane]} if gaps else {}),
			"roles": [r for r in snap["roles"] if r["lane"] == lane],
		}
		for lane in sorted(lanes - {OVERALL}, key=str)
	}
	if "step_cards" in snap:  # schema 2 only: schema-1 slices stay byte-identical
		for lane, piece in out.items():
			ids = {st["step_id"] for st in piece["steps"]}
			piece["step_cards"] = {sid: card for sid, card in snap["step_cards"].items() if sid in ids}
	out[OVERALL] = {
		"rules": [r for r in rules if r["step_id"] is None],
		**({"gaps": [g for g in snap["gaps"] if g["step_id"] is None]} if gaps else {}),
		"scope": snap["scope"],
	}
	if "context" in snap:
		out[OVERALL]["context"] = snap["context"]
	for key in A_OVERALL_KEYS:  # schema 5: catalog and the design's choices on the whole process
		if key in snap:
			out[OVERALL][key] = snap[key]
	return out


# Stage-A keys of schema 5 that sit on the Overall lane (Plan 13)
A_OVERALL_KEYS = ("catalog", "settings")


def _b_slices(snap: dict) -> dict[str, dict]:
	lane_of = {r["req_id"]: r.get("lane") for r in snap.get("requirements", [])}
	lanes = sorted({lane for lane in lane_of.values() if lane and lane != OVERALL}, key=str)

	def piece(lane):
		out = {
			"requirements": [r for r in snap.get("requirements", []) if (r.get("lane") or None) == lane],
			"gap_elements": [e for e in snap.get("gap_elements", []) if (lane_of.get(e["req_id"]) or None) == lane],
		}
		if "tests" in snap:  # schema 4: a test sits on its requirement's lane; standard tests on Overall (R110)
			out["tests"] = [t for t in snap["tests"] if (lane_of.get(t.get("req_id")) or None) == lane]
		return out

	out = {lane: piece(lane) for lane in lanes}
	out[OVERALL] = {**piece(None), "base_hash": snap.get("base_hash")}
	for key in B_INVENTORIES:  # schema 5: the inventories are signed on the Overall lane
		if key in snap:
			out[OVERALL][key] = snap[key]
	return out


def lane_hashes(snap: dict) -> dict[str, str]:
	return {lane: content_hash(piece) for lane, piece in lane_slices(snap).items()}
