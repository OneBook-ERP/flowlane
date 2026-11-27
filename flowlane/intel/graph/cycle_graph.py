"""Build the swimlane graph (nodes, edges, variants, gates) of a business cycle."""

import frappe

from flowlane.intel.catalog.variants import resolve_variant_steps
from flowlane.intel.graph import site_config

NEW = "__new__"
LOOPS = {"Amend": "rework", "Return": "return"}
EDGE_FIELDS = [
	"name",
	"from_doctype",
	"to_doctype",
	"kind",
	"method",
	"source_file",
	"source_line",
	"requires_submitted",
	"partial_allowed",
]


def build_cycle_graph(cycle: str) -> dict:
	members, notes = _members(cycle)
	nodes = [_node(m) for m in members] + [_start_node()]
	node_ids = {n["id"] for n in nodes}
	gates = site_config.gate_states(cycle)
	edges, stubs, related = _edges(node_ids, gates)
	variants = _variants(cycle, edges)
	_tag_edges(edges, variants)
	return {
		"cycle": cycle,
		"lanes": _lanes(nodes),
		"nodes": nodes,
		"edges": edges,
		"stubs": stubs,
		"related": related,
		"variants": variants,
		"notes": notes,
	}


def _members(cycle: str) -> tuple[list, list]:
	rows = frappe.get_all(
		"Intel Cycle Member",
		filters={"parent": cycle},
		fields=["member_doctype", "default_lane_hint"],
		order_by="idx asc",
	)
	present = [r for r in rows if frappe.db.exists("DocType", r.member_doctype)]
	notes = [
		f"{r.member_doctype} is not a DocType on this site; left out of the map"
		for r in rows
		if r not in present
	]
	return present, notes


def _node(member) -> dict:
	doctype = member.member_doctype
	lane = site_config.lane_for(doctype, member.default_lane_hint)
	workflows = site_config.workflows_for(doctype)
	return {
		"id": doctype,
		"label": doctype,
		"lane": lane["lane"],
		"lane_source": lane["source"],
		"roles": lane["roles"],
		"markers": site_config.markers_for(doctype),
		"workflow": workflows[0] if workflows else None,
		"missing": False,
	}


def _start_node() -> dict:
	return {
		"id": NEW,
		"label": "New",
		"lane": "Start",
		"lane_source": "hint",
		"roles": [],
		"markers": None,
		"workflow": None,
		"missing": False,
	}


def _lanes(nodes: list) -> list[str]:
	lanes = []
	for node in nodes:
		if node["lane"] not in lanes:
			lanes.append(node["lane"])
	return lanes


def _edges(node_ids: set, gates: list) -> tuple[list, list, list]:
	rows = frappe.get_all("Intel Transition", filters={"active": 1}, fields=EDGE_FIELDS, order_by="name asc")
	edges, stubs, related, seen = [], [], [], set()
	for row in rows:
		if row.from_doctype not in node_ids:
			continue
		if row.kind == "Dashboard":
			if row.to_doctype in node_ids:
				related.append({"from": row.from_doctype, "to": row.to_doctype, "kind": row.kind})
		elif row.to_doctype in node_ids:
			edges.append(_edge(row, gates))
		elif (row.from_doctype, row.to_doctype) not in seen:
			seen.add((row.from_doctype, row.to_doctype))
			stubs.append({"from": row.from_doctype, "to": row.to_doctype})
	return edges, stubs, related


def _edge(row, gates: list) -> dict:
	gate = next((g for g in gates if g["from"] == row.from_doctype and g["to"] == row.to_doctype), None)
	is_self = row.from_doctype == row.to_doctype
	return {
		"id": row.name,
		"from": row.from_doctype,
		"to": row.to_doctype,
		"kind": row.kind,
		"variants": [],
		"in_variant": False,
		"requires_submitted": bool(row.requires_submitted),
		"partial_allowed": bool(row.partial_allowed),
		"gate": gate,
		"blocked": bool(gate) and gate["open"] is False,
		"loop": LOOPS.get(row.kind) if is_self else None,
		"method": row.method,
		"source": _source(row),
	}


def _source(row) -> str:
	if row.source_file:
		return f"{row.source_file}:{row.source_line}"
	method = row.method or ""
	return "manual" if method.startswith("manual") else method


def _variants(cycle: str, edges: list) -> list[dict]:
	rows = frappe.get_all(
		"Intel Variant",
		filters={"cycle": cycle},
		fields=["variant_name", "is_default"],
		order_by="creation asc, name asc",
	)
	return [_variant(row, cycle, edges) for row in rows]


def _variant(row, cycle: str, edges: list) -> dict:
	edge_ids = []
	steps = resolve_variant_steps(row.variant_name, cycle)
	by_id = {edge["id"]: edge for edge in edges}
	for step in steps:
		pinned = by_id.get(step["transition"])
		if pinned and (pinned["from"], pinned["to"], pinned["kind"]) == (
			step["from_doctype"],
			step["to_doctype"],
			step["kind"],
		):
			matches = [pinned]  # the variant pins one transition (see method hint)
		else:
			matches = [
				e
				for e in edges
				if (e["from"], e["to"], e["kind"]) == (step["from_doctype"], step["to_doctype"], step["kind"])
			]
		for edge in matches:
			if edge["id"] not in edge_ids:
				edge_ids.append(edge["id"])
	return {
		"name": row.variant_name,
		"is_default": bool(row.is_default),
		"available": all(step["available"] for step in steps),
		"edge_ids": edge_ids,
	}


def _tag_edges(edges: list, variants: list) -> None:
	by_id = {edge["id"]: edge for edge in edges}
	for variant in variants:
		for edge_id in variant["edge_ids"]:
			by_id[edge_id]["variants"].append(variant["name"])
			by_id[edge_id]["in_variant"] = True
