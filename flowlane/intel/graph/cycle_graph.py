"""Build the swimlane graph (nodes, edges, variants, gates) of a business cycle."""

import frappe

from flowlane.intel import nodes as cycle_nodes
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
	"app",
	"is_custom_app",
	"inferred_via",
	"overridden_by",
]


def build_cycle_graph(cycle: str) -> dict:
	"""Nodes are cycle node ids (DocType, or DocType·sub-type); edge rule in flowlane.intel.nodes."""
	index = cycle_nodes.NodeIndex(cycle)
	members, notes = _members(index)
	nodes = [_node(m) for m in members] + [_start_node()]
	node_ids = [n["id"] for n in nodes]
	gates = site_config.gate_states(cycle)
	variant_steps = _variant_steps(cycle, index)
	grouped = cycle_nodes.nodes_by_doctype(node_ids)
	edges, stubs, related, outside = _edges(grouped, gates, _named_pairs(variant_steps, grouped))
	variants = [_variant(row, steps, edges, grouped) for row, steps in variant_steps]
	_tag_edges(edges, variants)
	return {
		"cycle": cycle,
		"lanes": _lanes(nodes),
		"nodes": nodes,
		"edges": edges,
		"stubs": stubs,
		"related": related,
		"code_outside": outside,
		"variants": variants,
		"notes": notes,
	}


def _members(index) -> tuple[list, list]:
	"""Member nodes on this site, plus notes for the members left out (NodeIndex drops DocTypes the site lacks)."""
	missing = index.missing
	if not missing:
		return index.member_nodes(), []
	app = frappe.db.get_value("Intel Cycle", index.cycle, "required_app")
	if app and app not in frappe.get_installed_apps():
		return index.member_nodes(), [f"App not installed: {app} is not installed on this site; {', '.join(missing)} left out of the map"]
	return index.member_nodes(), [f"{d} is not a DocType on this site; left out of the map" for d in missing]


def _node(member: dict) -> dict:
	doctype = member["doctype"]
	lane = site_config.lane_for(doctype, member["lane_hint"])
	workflows = site_config.workflows_for(doctype)
	node = {
		"id": member["id"],
		"label": cycle_nodes.label(member["id"]),
		"lane": lane["lane"],
		"lane_source": lane["source"],
		"roles": lane["roles"],
		"markers": site_config.markers_for(doctype),
		"workflow": workflows[0] if workflows else None,
		"missing": False,
	}
	if member["subtype"]:
		node["subtype"] = member["subtype"]
	if member.get("status"):
		node["status"] = member["status"]  # E3: {position, type} of a status step, for the state-machine layout
	if member.get("system_booked"):
		node["system_booked"] = True  # booked by the application inside another step: not role-checked
	return node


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


def _edges(grouped: dict, gates: list, named: dict) -> tuple[list, list, list, list]:
	"""`outside`: custom-app Code edges from a member to a DocType outside the cycle (a hook raising a document of
	another cycle), so the explorer can still list them on the source step."""
	rows = frappe.get_all("Intel Transition", filters={"active": 1}, fields=EDGE_FIELDS, order_by="name asc")
	edges, stubs, related, outside, seen = [], [], [], [], set()
	for row in rows:
		from_nodes = grouped.get(row.from_doctype)
		if not from_nodes:
			continue
		to_nodes = grouped.get(row.to_doctype)
		if row.kind == "Dashboard":
			for from_node, to_node in _pairs(from_nodes, to_nodes or [], row, named):
				related.append({"from": from_node, "to": to_node, "kind": row.kind})
		elif to_nodes:
			edges.extend(_edge(row, gates, *pair) for pair in _pairs(from_nodes, to_nodes, row, named))
		else:
			if row.kind == "Code" and row.is_custom_app:
				outside.extend(_outside(row, from_node) for from_node in from_nodes)
			for from_node in from_nodes:
				if (from_node, row.to_doctype) not in seen:
					seen.add((from_node, row.to_doctype))
					stubs.append({"from": from_node, "to": row.to_doctype})
	return edges, stubs, related, outside


def _outside(row, from_node: str) -> dict:
	return {
		"id": row.name,
		"from": from_node,
		"to": row.to_doctype,
		"kind": row.kind,
		"app": row.app,
		"is_custom_app": True,
		"inferred_via": row.inferred_via,
		"source": _source(row),
	}


def _pairs(from_nodes: list, to_nodes: list, row, named: dict) -> list:
	key = (row.from_doctype, row.to_doctype, row.kind)
	return cycle_nodes.edge_pairs(from_nodes, to_nodes, row.kind, named.get(key))


def _edge(row, gates: list, from_node: str, to_node: str) -> dict:
	gate = next((g for g in gates if g["from"] == row.from_doctype and g["to"] == row.to_doctype), None)
	is_self = row.from_doctype == row.to_doctype
	edge = {
		"id": cycle_nodes.edge_id(row.name, from_node, to_node, row.from_doctype, row.to_doctype),
		"from": from_node,
		"to": to_node,
		"kind": row.kind,
		"variants": [],
		"in_variant": False,
		"requires_submitted": bool(row.requires_submitted),
		"partial_allowed": bool(row.partial_allowed),
		"gate": gate,
		"blocked": bool(gate) and gate["open"] is False,
		"loop": LOOPS.get(row.kind) if is_self and from_node == to_node else None,
		"method": row.method,
		"source": _source(row),
		"app": row.app,
		"is_custom_app": bool(row.is_custom_app),
		"inferred_via": row.inferred_via,
		"overridden_by": row.overridden_by,
	}
	if edge["id"] != row.name:
		edge["transition"] = row.name
	return edge


def _source(row) -> str:
	if row.source_file:
		return f"{row.source_file}:{row.source_line}"
	method = row.method or ""
	return "manual" if method.startswith("manual") else method


def _variant_steps(cycle: str, index) -> list[tuple]:
	rows = frappe.get_all(
		"Intel Variant",
		filters={"cycle": cycle},
		fields=["variant_name", "is_default"],
		order_by="creation asc, name asc",
	)
	return [(row, resolve_variant_steps(row.variant_name, cycle, index)) for row in rows]


def _named_pairs(variant_steps: list, grouped: dict) -> dict:
	"""(from_doctype, to_doctype, kind) -> node pairs the cycle's variant steps name."""
	named: dict = {}
	for _row, steps in variant_steps:
		for step in steps:
			pairs = named.setdefault((step["from_doctype"], step["to_doctype"], step["kind"]), set())
			pairs.update(_step_pairs(step, grouped))
	return named


def _step_pairs(step: dict, grouped: dict) -> set:
	from_nodes = cycle_nodes.step_nodes(step["from_doctype"], step["from_subtype"], grouped)
	to_nodes = cycle_nodes.step_nodes(step["to_doctype"], step["to_subtype"], grouped)
	return {(f, t) for f in from_nodes for t in to_nodes}


def _variant(row, steps: list, edges: list, grouped: dict) -> dict:
	edge_ids = []
	for step in steps:
		pairs = _step_pairs(step, grouped)
		candidates = [e for e in edges if e["kind"] == step["kind"] and (e["from"], e["to"]) in pairs]
		# the variant pins one transition (see method hint) when it is among the candidates
		pinned = [e for e in candidates if e.get("transition", e["id"]) == step["transition"]]
		for edge in pinned or candidates:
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
