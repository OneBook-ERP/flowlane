"""Whitelisted endpoints behind the Process Intel Designer page."""

import json

import frappe

from flowlane.intel import nodes as cycle_nodes
from flowlane.intel import status
from flowlane.intel.design import clone as clone_module
from flowlane.intel.design import generate, regen
from flowlane.intel.design.guard import intel_write
from flowlane.intel.graph import site_config
from flowlane.intel.register.stepcodes import assign_design_codes

WRITE_ROLES = ("Intel Consultant", "System Manager")
READ_ROLES = WRITE_ROLES + ("Intel Approver", "Process Analyst")
OPEN_GAP = ("Open", "Built")
MAP_DOCTYPE = "Flowlane Process Map"
CONNECTION = "Flowlane Step Connection"
CONNECTION_FIELDS = ["name", "parent", "to_step", "label", "intel_transition", "intel_variant", "intel_state", "intel_override"]
ENTITIES = {
	"gap": "Intel Gap",
	"rule": "Intel Rule",
	"role_row": "Intel Role Matrix Row",
	"scope": "Intel Scope Item",
	"context": "Intel Context Item",
	"decision": "Intel Decision",
}


def _can_read() -> None:
	frappe.only_for(READ_ROLES)


def _has_write() -> bool:
	return bool(set(frappe.get_roles()) & set(WRITE_ROLES))


def _can_write() -> None:
	frappe.only_for(WRITE_ROLES)


def _intel_map(map: str) -> frappe._dict:
	row = frappe.db.get_value(
		MAP_DOCTYPE, map, ["name", "intel_role", "intel_cycle", "intel_company", "intel_variants", "map_title"], as_dict=True
	)
	if not row or not row.intel_role:
		frappe.throw(frappe._("{0} is not a Process Intel map").format(map))
	return row


# ---------------------------------------------------------------- listing / creation


@frappe.whitelist()
def list_designs() -> dict:
	_can_read()
	maps = frappe.get_all(
		MAP_DOCTYPE,
		filters={"intel_role": "To-Be Design", "intel_archived": 0},
		fields=["name", "intel_cycle", "intel_company", "map_title", "intel_variants", "intel_catalog_version"],
		order_by="modified desc",
	)
	designs = [
		{
			"map": m.name,
			"cycle": m.intel_cycle,
			"company": m.intel_company,
			"title": m.map_title,
			"variants": json.loads(m.intel_variants or "[]"),
			"catalog_version": m.intel_catalog_version,
			"counts": _counts(m.name),
		}
		for m in maps
	]
	from flowlane.intel.catalog.onebook import catalog_info

	return {"designs": designs, "can_write": _has_write(), "catalog": catalog_info()}


def _counts(map: str) -> dict:
	return {
		"deviations": _connection_count(map, "Deviation"),
		"gaps_open": frappe.db.count("Intel Gap", {"process_map": map, "status": ["in", OPEN_GAP]}),
		"rules": frappe.db.count("Intel Rule", {"process_map": map}),
		"roles": frappe.db.count("Intel Role Matrix Row", {"process_map": map}),
	}


def _connection_count(map: str, state: str) -> int:
	steps = frappe.get_all("Flowlane Map Step", filters={"process_map": map}, pluck="name")
	if not steps:
		return 0
	return frappe.db.count(CONNECTION, {"parent": ["in", steps], "parenttype": "Flowlane Map Step", "intel_state": state})


@frappe.whitelist()
def create_design(cycle: str, company: str, variants: list | None = None) -> str:
	_can_write()
	return generate.generate_tobe(cycle, company, _as_list(variants) or None)


@frappe.whitelist()
def clone_design(map: str, company: str) -> str:
	_can_write()
	_intel_map(map)
	return clone_module.clone_design(map, company)


def _as_list(value) -> list | None:
	return json.loads(value) if isinstance(value, str) else value


# ---------------------------------------------------------------- reading a design


@frappe.whitelist()
def get_design(map: str) -> dict:
	_can_read()
	m = _intel_map(map)
	variants = json.loads(m.intel_variants or "[]")
	gaps = _rows("Intel Gap", map)
	graph = _graph(m, gaps)
	return {
		"map": map,
		"can_write": _has_write(),
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"variants_selected": variants,
		"graph": graph,
		"gaps": gaps,
		"rules": _rows("Intel Rule", map),
		"roles": _rows("Intel Role Matrix Row", map),
		"scope": _rows("Intel Scope Item", map),
		"context": _rows("Intel Context Item", map),
		"decisions": _rows("Intel Decision", map),
		"register": _register_summary(map),
		"summary": _summary(m, graph, gaps),
		"proposals": regen.compute_proposals(map),
		"catalog": _catalog(map),
	}


def _catalog(map: str) -> dict:
	from flowlane.intel.catalog.onebook import design_info

	return design_info(map)


def _register_summary(map: str) -> dict:
	from flowlane.intel.api.register import register_summary

	return register_summary(map)


def _rows(doctype: str, map: str) -> list[dict]:
	return frappe.get_all(doctype, filters={"process_map": map}, fields=["*"], order_by="creation asc, name asc")


def _graph(m, gaps: list[dict]) -> dict:
	steps = frappe.get_all(
		"Flowlane Map Step",
		filters={"process_map": m.name},
		fields=["name", "step_id", "step_name", "erpnext_doctype", "intel_subtype", "lane_role", "intel_state", "sequence", "intel_step_code"],
		order_by="sequence asc",
	)
	node_ids = _unique_node_ids(steps)
	open_gaps = _open_gap_counts(gaps)
	nodes = [_node(s, node_ids[s.name], open_gaps.get(s.name, 0)) for s in steps]
	edges = _edges(m, steps, node_ids)
	gates = site_config.gate_states(m.intel_cycle)
	for edge in edges:
		_add_gate(edge, gates)
	return {
		"cycle": m.intel_cycle,
		"lanes": _lanes(nodes),
		"nodes": nodes,
		"edges": edges,
		"stubs": [],
		"related": [],
		"variants": _variants(m, edges),
		"notes": [],
	}


def _node_id(step) -> str:
	if step.step_id == generate.START_ID:
		return generate.NEW
	if step.intel_state == "Manual" or not step.erpnext_doctype:
		return f"manual:{step.step_id}"
	return cycle_nodes.node_id(step.erpnext_doctype, step.intel_subtype)


def _unique_node_ids(steps: list) -> dict:
	ids, taken = {}, set()
	for step in steps:
		node_id = _node_id(step)
		if node_id in taken:
			node_id = f"{node_id}:{step.step_id}"
		taken.add(node_id)
		ids[step.name] = node_id
	return ids


def _open_gap_counts(gaps: list[dict]) -> dict:
	counts = {}
	for gap in gaps:
		if gap.status in OPEN_GAP and gap.map_step:
			counts[gap.map_step] = counts.get(gap.map_step, 0) + 1
	return counts


def _node(step, node_id: str, gap_count: int) -> dict:
	doctype = step.erpnext_doctype
	workflows = site_config.workflows_for(doctype) if doctype else []
	return {
		"id": node_id,
		"label": "New" if step.step_id == generate.START_ID else step.step_name,
		"lane": step.lane_role,
		"lane_source": "design",
		"roles": [],
		"markers": site_config.markers_for(doctype) if doctype else None,
		"workflow": workflows[0] if workflows else None,
		"missing": False,
		"step": step.name,
		"step_code": step.get("intel_step_code"),
		"intel_state": "Gap" if gap_count else step.intel_state,
		"gap_count": gap_count,
		**({"subtype": step.intel_subtype} if step.intel_subtype else {}),
		**_status(doctype, step.intel_subtype),
	}


def _status(doctype: str | None, subtype: str | None) -> dict:
	"""A status step (E3) carries {position, type} for the state-machine layout."""
	found = status.node_status(doctype, subtype)
	return {"status": found} if found else {}


def _lanes(nodes: list[dict]) -> list[str]:
	lanes = []
	for node in nodes:
		if node["lane"] not in lanes:
			lanes.append(node["lane"])
	return lanes


def _edges(m, steps: list, node_ids: dict) -> list[dict]:
	if not steps:
		return []
	rows = frappe.get_all(
		CONNECTION,
		filters={"parent": ["in", [s.name for s in steps]], "parenttype": "Flowlane Map Step"},
		fields=CONNECTION_FIELDS,
		order_by="parent asc, idx asc",
	)
	transitions = _transitions({r.intel_transition for r in rows if r.intel_transition})
	variant_names = _variant_names(m.intel_cycle)
	return [
		_edge(r, node_ids, transitions.get(r.intel_transition), variant_names.get(r.intel_variant))
		for r in rows
		if r.to_step in node_ids
	]


def _transitions(names: set) -> dict:
	rows = frappe.get_all(
		"Intel Transition",
		filters={"name": ["in", list(names)]} if names else {"name": ""},
		fields=["name", "kind", "method", "source_file", "source_line", "requires_submitted", "partial_allowed"],
	)
	return {r.name: r for r in rows}


def _variant_names(cycle: str) -> dict:
	rows = frappe.get_all("Intel Variant", filters={"cycle": cycle}, fields=["name", "variant_name"])
	return {r.name: r.variant_name for r in rows}


def _edge(row, node_ids: dict, transition, variant: str | None) -> dict:
	source, target = node_ids[row.parent], node_ids[row.to_step]
	return {
		"id": row.name,
		"from": source,
		"to": target,
		"kind": transition.kind if transition else "Manual",
		"variants": [variant] if variant else [],
		"in_variant": True,
		"requires_submitted": bool(transition and transition.requires_submitted),
		"partial_allowed": bool(transition and transition.partial_allowed),
		"gate": None,
		"blocked": False,
		"loop": None,
		"method": transition.method if transition else None,
		"source": _transition_source(transition),
		"intel_state": row.intel_state,
		"variant": variant,
		"override": bool(row.intel_override),
		"label": row.label,
	}


def _transition_source(transition) -> str:
	if not transition:
		return "manual"
	if transition.source_file:
		return f"{transition.source_file}:{transition.source_line}"
	method = transition.method or ""
	return "manual" if method.startswith("manual") else method


def _add_gate(edge: dict, gates: list) -> None:
	"""Gates are DocType-level: a sub-typed node matches by its DocType."""
	ends = (cycle_nodes.split(edge["from"])[0], cycle_nodes.split(edge["to"])[0])
	gate = next((g for g in gates if (g["from"], g["to"]) == ends), None)
	edge["gate"] = gate
	edge["blocked"] = bool(gate) and gate["open"] is False


def _variants(m, edges: list[dict]) -> list[dict]:
	rows = frappe.get_all(
		"Intel Variant",
		filters={"cycle": m.intel_cycle},
		fields=["variant_name", "is_default"],
		order_by="creation asc, name asc",
	)
	selected = set(json.loads(m.intel_variants or "[]"))
	return [
		{
			"name": r.variant_name,
			"is_default": bool(r.is_default),
			"available": True,
			"selected": r.variant_name in selected,
			"edge_ids": [e["id"] for e in edges if r.variant_name in e["variants"]],
		}
		for r in rows
	]


def _n(count: int, noun: str) -> str:
	return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _summary(m, graph: dict, gaps: list[dict]) -> dict:
	standard = frappe.db.count("Flowlane Map Step", {"process_map": m.name, "intel_state": "Standard"})
	deviations = sum(1 for e in graph["edges"] if e["intel_state"] == "Deviation")
	gaps_open = sum(1 for g in gaps if g.status in OPEN_GAP)
	rules = frappe.db.count("Intel Rule", {"process_map": m.name})
	role_rules = frappe.db.count("Intel Role Matrix Row", {"process_map": m.name})
	return {
		"standard_steps": standard,
		"deviations": deviations,
		"gaps_open": gaps_open,
		"rules": rules,
		"role_rules": role_rules,
		"text": (
			f"Standard {m.intel_cycle} + {_n(deviations, 'deviation')} + {_n(gaps_open, 'gap')} + {_n(rules, 'rule')} + {_n(role_rules, 'role rule')}"
		),
	}


# ---------------------------------------------------------------- variants / proposals


@frappe.whitelist()
def set_variants(map: str, variants: list) -> list[dict]:
	_can_write()
	m = _intel_map(map)
	names = _as_list(variants) or []
	known = set(frappe.get_all("Intel Variant", filters={"cycle": m.intel_cycle}, pluck="variant_name"))
	unknown = [n for n in names if n not in known]
	if unknown:
		frappe.throw(frappe._("Unknown variant(s) for {0}: {1}").format(m.intel_cycle, ", ".join(unknown)))
	with intel_write():
		frappe.db.set_value(MAP_DOCTYPE, map, "intel_variants", json.dumps(names))
	return regen.compute_proposals(map)


@frappe.whitelist()
def apply_proposals(map: str, ids: list) -> dict:
	_can_write()
	_intel_map(map)
	return regen.apply_proposals(map, _as_list(ids) or [])


# ---------------------------------------------------------------- gap / rule / role / scope CRUD


def _save(kind: str, doc) -> dict:
	_can_write()
	values = frappe.parse_json(doc) if isinstance(doc, str) else dict(doc)
	doctype = ENTITIES[kind]
	if kind == "gap":  # approval, IDs and the legacy flag are server-set (C1, I7)
		from flowlane.intel.register.requirement import GAP_SERVER_FIELDS

		values = {k: v for k, v in values.items() if k not in GAP_SERVER_FIELDS}
	if values.get("name"):
		row = frappe.get_doc(doctype, values["name"])
		_intel_map(row.process_map)
		values.pop("process_map", None)  # a row never moves between maps
		row.update({k: v for k, v in values.items() if k not in ("doctype", "name")})
	else:
		_intel_map(values.get("process_map"))
		row = frappe.get_doc({**values, "doctype": doctype})
	_check_step(row)
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


def _check_step(row) -> None:
	step = row.get("map_step")
	if step and frappe.db.get_value("Flowlane Map Step", step, "process_map") != row.process_map:
		frappe.throw(frappe._("Step {0} does not belong to this map").format(step))


def _delete(kind: str, name: str) -> None:
	_can_write()
	doctype = ENTITIES[kind]
	_intel_map(frappe.db.get_value(doctype, name, "process_map"))
	with intel_write():
		frappe.delete_doc(doctype, name, ignore_permissions=True)


@frappe.whitelist()
def save_gap(doc: dict) -> dict:
	return _save("gap", doc)


@frappe.whitelist()
def delete_gap(name: str) -> None:
	if frappe.db.get_value("Intel Gap", name, "gap_id"):
		frappe.throw(frappe._("This gap element has an ID: withdraw it instead"))
	_delete("gap", name)


@frappe.whitelist()
def save_rule(doc: dict) -> dict:
	return _save("rule", doc)


@frappe.whitelist()
def delete_rule(name: str) -> None:
	_delete("rule", name)


@frappe.whitelist()
def save_role_row(doc: dict) -> dict:
	return _save("role_row", doc)


@frappe.whitelist()
def delete_role_row(name: str) -> None:
	_delete("role_row", name)


@frappe.whitelist()
def save_scope(doc: dict) -> dict:
	return _save("scope", doc)


@frappe.whitelist()
def delete_scope(name: str) -> None:
	_delete("scope", name)


# ---------------------------------------------------------------- manual steps and connections


@frappe.whitelist()
def add_manual_step(map: str, label: str, lane: str, after_doctype: str | None = None) -> str:
	_can_write()
	_intel_map(map)
	source = _step_for(map, after_doctype) if after_doctype else None
	if after_doctype and not source:
		frappe.throw(frappe._("{0} is not a step of this design").format(after_doctype))
	with intel_write():
		step = frappe.get_doc(
			{
				"doctype": "Flowlane Map Step",
				"process_map": map,
				"step_id": f"M-{frappe.generate_hash(length=8)}",
				"step_name": label,
				"node_type": "Process/Task",
				"lane_role": generate._ensure_lane(lane),
				"sequence": _max_sequence(map) + 1,
				"intel_managed": 0,
				"intel_state": "Manual",
			}
		).insert(ignore_permissions=True)
		if source:
			_append_manual_connection(source, step.name)
		assign_design_codes(map)
	return step.name


def _max_sequence(map: str) -> int:
	rows = frappe.get_all("Flowlane Map Step", filters={"process_map": map}, pluck="sequence", order_by="sequence desc", limit=1)
	return rows[0] or 0 if rows else 0


def _step_for(map: str, node: str) -> str | None:
	"""`node` is a step's node id (DocType, DocType·sub-type) or __new__."""
	step_id = generate.START_ID if node == generate.NEW else node
	return frappe.db.get_value("Flowlane Map Step", {"process_map": map, "step_id": step_id})


def _append_manual_connection(source: str, target: str) -> None:
	doc = frappe.get_doc("Flowlane Map Step", source)
	doc.append("connections", {"to_step": target, "intel_state": "Manual"})
	doc.save(ignore_permissions=True)


def _connection_parent(map: str, connection_name: str):
	parent = frappe.db.get_value(CONNECTION, connection_name, "parent")
	if not parent or frappe.db.get_value("Flowlane Map Step", parent, "process_map") != map:
		frappe.throw(frappe._("Connection {0} is not part of this design").format(connection_name))
	doc = frappe.get_doc("Flowlane Map Step", parent)
	return doc, next(r for r in doc.connections if r.name == connection_name)


def _suppress_connection(map: str, source: str, target: str, variant: str | None) -> None:
	"""Remember the (source, target) pair so regen does not re-propose a path the consultant moved or removed."""
	ids = {s.name: s.step_id for s in frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["name", "step_id"])}
	name = frappe.db.get_value("Intel Variant", variant, "variant_name") if variant else None
	regen.suppress(map, ids[source], ids[target], name or variant)


@frappe.whitelist()
def update_connection(map: str, connection_name: str, to_step: str | None = None, label: str | None = None) -> dict:
	_can_write()
	_intel_map(map)
	doc, row = _connection_parent(map, connection_name)
	managed = regen._is_managed(row)
	retargeted = bool(to_step) and to_step != row.to_step
	old_target = row.to_step
	if retargeted and to_step == doc.name:
		frappe.throw(frappe._("A connection cannot point back at its own step"))
	if retargeted and frappe.db.get_value("Flowlane Map Step", to_step, "process_map") != map:
		frappe.throw(frappe._("Step {0} does not belong to this design").format(to_step))
	if retargeted:
		row.to_step = to_step
	if label is not None:
		row.label = label
	with intel_write():
		doc.save(ignore_permissions=True)
		if retargeted and managed:
			_suppress_connection(map, doc.name, old_target, row.intel_variant)
			regen.mark_override(connection_name)
	return frappe.db.get_value(CONNECTION, connection_name, CONNECTION_FIELDS, as_dict=True)


@frappe.whitelist()
def delete_connection(map: str, connection_name: str) -> None:
	_can_write()
	_intel_map(map)
	doc, row = _connection_parent(map, connection_name)
	managed, variant, target = regen._is_managed(row), row.intel_variant, row.to_step
	with intel_write():
		doc.remove(row)
		doc.save(ignore_permissions=True)
		if managed and variant:
			_suppress_connection(map, doc.name, target, variant)
