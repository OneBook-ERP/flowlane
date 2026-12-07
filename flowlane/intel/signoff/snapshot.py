"""Canonical, hashable snapshot of a To-Be design (pure reads; no timestamps, no clone-unstable names)."""

import hashlib
import json

import frappe

from flowlane.intel.graph import site_config

CONNECTION = "Flowlane Step Connection"
OVERALL_SECTIONS = ("steps", "connections", "rules", "roles", "gaps", "scope", "gates")
# 2: + `schema` and `step_cards` (frozen step cards, roadmap §4.8.3, R59). Stored snapshots are never rebuilt, so packs
# signed before keep their content_hash; a snapshot without `step_cards` slices and hashes exactly as schema 1.
SNAPSHOT_SCHEMA = 2


def build_snapshot(map: str, schema: int = SNAPSHOT_SCHEMA, js_unread_reason: str | None = None) -> dict:
	"""`schema=1` builds the pre-step-card shape (no `schema`, no `step_cards`): what packs signed before Plan 10 froze,
	so an unedited design still rebuilds to their hash; also enough for callers that only need the lanes."""
	m = frappe.db.get_value(
		"Flowlane Process Map", map, ["intel_cycle", "intel_company", "intel_variants"], as_dict=True
	)
	step_rows = frappe.get_all(
		"Flowlane Map Step",
		filters={"process_map": map},
		fields=["name", "step_id", "step_name", "erpnext_doctype", "intel_subtype", "lane_role", "intel_state"],
	)
	step_ids = {s.name: s.step_id for s in step_rows}
	snap = {
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"variants": sorted(json.loads(m.intel_variants or "[]")),
		"steps": [_step(s) for s in step_rows],
		"connections": _connections(step_ids),
		"rules": _rules(map, step_ids),
		"roles": _roles(map),
		"gaps": _gaps(map, step_ids),
		"scope": _scope(map),
		"gates": _gates(m.intel_cycle),
	}
	if schema >= 2:
		snap["schema"] = schema
		snap["step_cards"] = _step_cards(m.intel_cycle, step_rows, js_unread_reason)
	return _sorted(snap)


def rebuild_args(stored: dict) -> dict:
	"""build_snapshot arguments that reproduce a stored snapshot from an unedited design: the schema it was built with
	and the consultant's JavaScript acknowledgement it froze (R59d)."""
	reasons = {c.get("js_unread_ack") for c in (stored.get("step_cards") or {}).values() if c.get("js_unread_ack")}
	return {"schema": stored.get("schema", 1), "js_unread_reason": next(iter(sorted(reasons)), None)}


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


def _step(s) -> dict:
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
	return out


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


def _gaps(map: str, step_ids: dict) -> list[dict]:
	"""Gaps from before the register only (`legacy`, or not yet migrated: no requirement), read through the four
	fields they froze, so a register element added later never changes a schema-1/2 rebuild (R70)."""
	rows = frappe.get_all(
		"Intel Gap",
		filters={"process_map": map},
		or_filters={"legacy": 1, "requirement": ["is", "not set"]},
		fields=["map_step", "gap_type", "title", "acceptance_test"],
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
	"""
	lane_of = {s["step_id"]: s["lane"] for s in snap["steps"]}
	rules = [{k: v for k, v in r.items() if k != "approval_state"} for r in snap["rules"]]  # frozen state is in content_hash, not lane hashes
	lanes = {s["lane"] for s in snap["steps"]} | {r["lane"] for r in snap["roles"] if r["lane"]}
	out = {
		lane: {
			"steps": [s for s in snap["steps"] if s["lane"] == lane],
			"connections": [c for c in snap["connections"] if lane_of.get(c["from"]) == lane],
			"rules": [r for r in rules if lane_of.get(r["step_id"]) == lane],
			"gaps": [g for g in snap["gaps"] if lane_of.get(g["step_id"]) == lane],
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
		"gaps": [g for g in snap["gaps"] if g["step_id"] is None],
		"scope": snap["scope"],
	}
	return out


def lane_hashes(snap: dict) -> dict[str, str]:
	return {lane: content_hash(piece) for lane, piece in lane_slices(snap).items()}
