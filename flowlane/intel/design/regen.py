"""Reviewable regenerate proposals for a To-Be design: nothing is applied unless the consultant ticks it."""

import hashlib
import json

import frappe

from flowlane.intel import nodes
from flowlane.intel.catalog.variants import resolve_variant_steps
from flowlane.intel.design.generate import START_ID, _ensure_connection, _ensure_step, _lane_hints
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register.stepcodes import assign_design_codes

UNAVAILABLE_SUFFIX = " (not available on this version)"
MANAGED_STATES = ("Standard", "Deviation")
GAPS_KEPT = "has gaps — kept"


def compute_proposals(map: str) -> list[dict]:
	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	selected = _selected_variants(map, cycle)
	edges = _edges(map)
	index = nodes.NodeIndex(cycle)  # member rows read once for every variant resolved below
	proposals = _add_proposals(map, cycle, selected, edges, index)
	proposals += _managed_proposals(map, cycle, selected, edges, index)
	return proposals


def apply_proposals(map: str, ids: list[str]) -> dict:
	wanted = set(ids)
	counts = {"added": 0, "marked_unavailable": 0, "relinked": 0, "removed": 0, "skipped": 0}
	hints = _lane_hints(frappe.db.get_value("Flowlane Process Map", map, "intel_cycle"))
	with intel_write():
		for proposal in compute_proposals(map):
			if proposal["id"] not in wanted:
				continue
			handler = {
				"add_connection": lambda p: _apply_add(map, p, hints),
				"unavailable": lambda p: _apply_unavailable(map, p),
				"relink": lambda p: _apply_relink(map, p),
				"remove_variant_connection": lambda p: _apply_remove(map, p),
			}[proposal["action"]]
			counts[handler(proposal)] += 1
		assign_design_codes(map)
	return counts


def mark_override(connection_name: str) -> None:
	frappe.db.set_value("Flowlane Step Connection", connection_name, "intel_override", 1)


def _selected_variants(map: str, cycle: str) -> list[dict]:
	names = json.loads(frappe.db.get_value("Flowlane Process Map", map, "intel_variants") or "[]")
	rows = frappe.get_all(
		"Intel Variant",
		filters={"cycle": cycle, "variant_name": ["in", names]},
		fields=["name", "variant_name", "is_default"],
	)
	return sorted(rows, key=lambda r: (not r.is_default, r.variant_name))


def _step_id_map(map: str) -> dict[str, str]:
	return {
		r.name: r.step_id
		for r in frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["name", "step_id"])
	}


def _edges(map: str) -> dict:
	"""(from step_id, to step_id) -> every connection row on that pair (+ source step name)."""
	ids = _step_id_map(map)
	edges = {}
	for name, step_id in ids.items():
		for row in frappe.get_doc("Flowlane Map Step", name).connections:
			edges.setdefault((step_id, ids.get(row.to_step)), []).append(frappe._dict(row.as_dict(), source=name))
	return edges


def _id_of(node: str) -> str:
	"""Step id of a cycle node (DocType, DocType·sub-type, or __new__)."""
	return START_ID if node == "__new__" else node


def _proposal(action, from_id, to_id, variant, transition, reason) -> dict:
	key = json.dumps([action, from_id, to_id, variant, transition])
	return {
		"id": hashlib.sha1(key.encode()).hexdigest()[:16],
		"action": action,
		"from": from_id,
		"to": to_id,
		"variant": variant,
		"transition": transition,
		"reason": reason,
	}


def _add_proposals(map: str, cycle: str, selected: list[dict], edges: dict, index=None) -> list[dict]:
	proposals, seen = [], set(_suppressed(map))
	for variant in selected:
		for step in resolve_variant_steps(variant.variant_name, cycle, index):
			pair = (_id_of(step["from_node"]), _id_of(step["to_node"]))
			if pair[0] == pair[1] or pair in edges or pair in seen:
				continue
			seen.add(pair)
			proposals.append(
				_proposal("add_connection", *pair, variant.name, step["transition"], f"Variant {variant.variant_name} needs this path")
			)
	return proposals


def _wanted_pairs(cycle: str, selected: list[dict], index=None) -> set:
	steps = (s for v in selected for s in resolve_variant_steps(v.variant_name, cycle, index))
	return {(_id_of(s["from_node"]), _id_of(s["to_node"])) for s in steps}


def _managed_proposals(map: str, cycle: str, selected: list[dict], edges: dict, index=None) -> list[dict]:
	selected_names = {v.name for v in selected}
	wanted = _wanted_pairs(cycle, selected, index)
	gapped = _gapped_steps(map)
	resolved = {v.name: _resolved_pairs(v, cycle, index) for v in selected}
	proposals = []
	rows = [(pair, row) for pair, group in edges.items() for row in group]
	for pair, row in rows:
		if not _is_managed(row) or not row.intel_variant:
			continue
		if row.intel_variant not in selected_names:
			if pair in wanted:
				continue
			kept = row.source in gapped or row.to_step in gapped
			proposals.append(
				_proposal(
					"remove_variant_connection", *pair, row.intel_variant, row.intel_transition,
					GAPS_KEPT if kept else "Variant no longer selected",
				)
			)
		elif _is_inactive(row):
			replacement = _replacement(row, pair, resolved[row.intel_variant])
			if replacement:
				proposals.append(
					_proposal("relink", *pair, row.intel_variant, replacement, "Transition was replaced by an active one for the same path")
				)
			elif not (row.label or "").endswith(UNAVAILABLE_SUFFIX):
				proposals.append(
					_proposal("unavailable", *pair, row.intel_variant, row.intel_transition, "Transition is not available on this site version")
				)
	return proposals


def _resolved_pairs(variant, cycle: str, index=None) -> dict:
	steps = resolve_variant_steps(variant.variant_name, cycle, index)
	return {(_id_of(s["from_node"]), _id_of(s["to_node"])): s for s in steps}


def _replacement(row, pair: tuple, resolved: dict) -> str | None:
	"""Active transition now resolved for the same (from, to, kind), if it differs from the row's dead one."""
	step = resolved.get(pair)
	if not (step and step["available"] and step["transition"] != row.intel_transition):
		return None
	old_kind = frappe.db.get_value("Intel Transition", row.intel_transition, "kind")
	return step["transition"] if old_kind == step["kind"] else None


def _is_managed(row) -> bool:
	return row.intel_state in MANAGED_STATES and not row.intel_override


def _suppressed(map: str) -> set:
	raw = frappe.db.get_value("Flowlane Process Map", map, "intel_suppressed") or "[]"
	return {tuple(item[:2]) for item in json.loads(raw)}


def suppress(map: str, from_node: str, to_node: str, variant: str) -> None:
	"""Remember a rejected add so it is not proposed again (ends are step ids / node ids)."""
	items = json.loads(frappe.db.get_value("Flowlane Process Map", map, "intel_suppressed") or "[]")
	entry = [_id_of(from_node), _id_of(to_node), variant]
	if entry not in items:
		items.append(entry)
		frappe.db.set_value("Flowlane Process Map", map, "intel_suppressed", json.dumps(items))


def _is_inactive(row) -> bool:
	return bool(row.intel_transition) and not frappe.db.get_value("Intel Transition", row.intel_transition, "active")


def _gapped_steps(map: str) -> set:
	return set(frappe.get_all("Intel Gap", filters={"process_map": map, "map_step": ["is", "set"]}, pluck="map_step"))


def _step_name(map: str, step_id: str) -> str | None:
	return frappe.db.get_value("Flowlane Map Step", {"process_map": map, "step_id": step_id})


def _apply_add(map: str, proposal: dict, hints: dict) -> str:
	source, _ = _ensure_step(map, _node_of(proposal["from"]), hints)
	target, _ = _ensure_step(map, _node_of(proposal["to"]), hints)
	variant = frappe.db.get_value("Intel Variant", proposal["variant"], ["variant_name", "is_default"], as_dict=True)
	added = _ensure_connection(
		source, target, {"transition": proposal["transition"]}, proposal["variant"], variant.variant_name, bool(variant.is_default)
	)
	return "added" if added else "skipped"


def _node_of(step_id: str) -> str:
	return "__new__" if step_id == START_ID else step_id


def _apply_unavailable(map: str, proposal: dict) -> str:
	doc, row = _find_connection(map, proposal)
	if not row:
		return "skipped"
	variant_name = frappe.db.get_value("Intel Variant", proposal["variant"], "variant_name")
	row.label = (row.label or variant_name) + UNAVAILABLE_SUFFIX
	doc.save(ignore_permissions=True)
	return "marked_unavailable"


def _apply_relink(map: str, proposal: dict) -> str:
	doc, row = _find_connection(map, proposal)
	if not row:
		return "skipped"
	row.intel_transition = proposal["transition"]
	label = (row.label or "").removesuffix(UNAVAILABLE_SUFFIX)
	variant = frappe.db.get_value("Intel Variant", proposal["variant"], ["variant_name", "is_default"], as_dict=True)
	# the default variant's edge has no label of its own; the name was only added by "unavailable"
	row.label = None if not label or (variant.is_default and label == variant.variant_name) else label
	doc.save(ignore_permissions=True)
	return "relinked"


def _apply_remove(map: str, proposal: dict) -> str:
	if proposal["reason"] == GAPS_KEPT:
		return "skipped"
	doc, row = _find_connection(map, proposal)
	if not row:
		return "skipped"
	doc.remove(row)
	doc.save(ignore_permissions=True)
	return "removed"


def _find_connection(map: str, proposal: dict):
	source, target = _step_name(map, proposal["from"]), _step_name(map, proposal["to"])
	if not (source and target):
		return None, None
	doc = frappe.get_doc("Flowlane Map Step", source)
	row = next(
		(
			r
			for r in doc.connections
			if r.to_step == target and _is_managed(r) and r.intel_variant == proposal["variant"]
		),
		None,
	)
	return doc, row
