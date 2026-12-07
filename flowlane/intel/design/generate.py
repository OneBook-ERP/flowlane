"""Generate a To-Be design (Process Map + steps + connections) from chosen Intel variants."""

import json

import frappe
from frappe.utils.synchronization import filelock

from flowlane.intel import nodes
from flowlane.intel.catalog.variants import resolve_variant_steps
from flowlane.intel.design.guard import intel_write
from flowlane.intel.design.hierarchy import ensure_design_parent
from flowlane.intel.graph.site_config import (
	lane_for,
	gate_states,
	role_family,
	workflows_for,
)

START_ID = "START"
NEW = "__new__"
START_LANE = "Start"


def generate_tobe(cycle: str, company: str, variant_names: list[str] | None = None) -> str:
	with filelock(f"intel_tobe_{frappe.scrub(cycle)}_{frappe.scrub(company)}", timeout=30):
		existing = _existing_map(cycle, company)
		if existing:
			return existing
		variant_names = variant_names or [_default_variant(cycle)]
		map_name = _create_map(cycle, company, variant_names)
		apply_variants(map_name, variant_names)
		suggest_rules_and_roles(map_name)
		return map_name


def _existing_map(cycle: str, company: str) -> str | None:
	return frappe.db.get_value(
		"Flowlane Process Map",
		{"intel_cycle": cycle, "intel_company": company, "intel_archived": 0, "intel_role": "To-Be Design"},
	)


def _create_map(cycle: str, company: str, variant_names: list[str]) -> str:
	from flowlane.intel.catalog.onebook import current_version

	title = frappe.db.get_value("Intel Cycle", cycle, "title") or cycle
	sub_process = ensure_design_parent(cycle)
	with intel_write():
		return frappe.get_doc(
			{
				"doctype": "Flowlane Process Map",
				"sub_process": sub_process,
				"map_title": f"{title} — {company}",
				"map_type": "To-Be",
				"direction": "Left-to-Right",
				"intel_role": "To-Be Design",
				"intel_cycle": cycle,
				"intel_company": company,
				"version_label": _free_label(sub_process, "To-Be", company),
				"intel_variants": json.dumps(variant_names),
				"intel_catalog_version": current_version(),
			}
		).insert(ignore_permissions=True).name


def _free_label(sub_process: str, map_type: str, company: str) -> str:
	"""Free version label in the scope Flowlane's uniqueness check uses (sub process + map type, archived included)."""
	taken = set(
		frappe.get_all(
			"Flowlane Process Map",
			filters={"sub_process": sub_process, "map_type": map_type},
			pluck="version_label",
		)
	)
	label, n = company, 1
	while label in taken:
		n += 1
		label = f"{company} ({n})"
	return label


def _default_variant(cycle: str) -> str:
	name = frappe.db.get_value("Intel Variant", {"cycle": cycle, "is_default": 1}, "variant_name")
	if not name:
		frappe.throw(f"Cycle {cycle} has no default variant")
	return name


def apply_variants(map: str, variant_names: list[str]) -> dict:
	"""Steps are cycle nodes (step_id = node id: the DocType, or DocType·sub-type); loops on one node are skipped."""
	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	index = nodes.NodeIndex(cycle)
	hints = _lane_hints(cycle, index)
	counts = {"added_steps": 0, "added_connections": 0}
	with intel_write():
		for variant_name, is_default in _default_first(cycle, variant_names):
			for step in resolve_variant_steps(variant_name, cycle, index):
				if step["from_node"] == step["to_node"]:
					continue
				source, created_a = _ensure_step(map, step["from_node"], hints)
				target, created_b = _ensure_step(map, step["to_node"], hints)
				counts["added_steps"] += created_a + created_b
				counts["added_connections"] += _ensure_connection(
					source, target, step, frappe.db.get_value("Intel Variant", {"cycle": cycle, "variant_name": variant_name}), variant_name, is_default
				)
	return counts


def _default_first(cycle: str, variant_names: list[str]) -> list[tuple[str, bool]]:
	flagged = [
		(name, bool(frappe.db.get_value("Intel Variant", {"cycle": cycle, "variant_name": name}, "is_default")))
		for name in variant_names
	]
	return sorted(flagged, key=lambda pair: not pair[1])


def _lane_hints(cycle: str, index=None) -> dict:
	"""Lane hint per node id and per DocType (first row of the DocType wins, as before)."""
	hints: dict = {}
	for entry in (index or nodes.NodeIndex(cycle)).member_nodes():
		hints.setdefault(entry["id"], entry["lane_hint"])
		hints.setdefault(entry["doctype"], entry["lane_hint"])
	return hints


def _ensure_step(map: str, node: str, hints: dict) -> tuple[str, int]:
	"""`node` is a cycle node id (DocType, DocType·sub-type) or __new__."""
	step_id = START_ID if node == NEW else node
	name = frappe.db.get_value("Flowlane Map Step", {"process_map": map, "step_id": step_id})
	if name:
		return name, 0
	is_start = node == NEW
	doctype, subtype = (None, None) if is_start else nodes.split(node)
	hint = hints.get(node, hints.get(doctype))
	lane = _ensure_lane(START_LANE if is_start else lane_for(doctype, hint)["lane"])
	doc = frappe.get_doc(
		{
			"doctype": "Flowlane Map Step",
			"process_map": map,
			"step_id": step_id,
			"step_name": "Start" if is_start else nodes.label(node),
			"erpnext_doctype": doctype,
			"intel_subtype": subtype,
			"node_type": "Start/End" if is_start else "Process/Task",
			"lane_role": lane,
			"sequence": frappe.db.count("Flowlane Map Step", {"process_map": map}) + 1,
			"intel_managed": 1,
			"intel_state": "Standard" if is_start or not _is_configured(doctype) else "Configured",
			"intel_step_code": _step_code(map, step_id),
		}
	).insert(ignore_permissions=True)
	return doc.name, 1


def _step_code(map: str, step_id: str) -> str:
	from flowlane.intel.register import stepcodes

	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	return f"{cycle}.{stepcodes.START_CODE}" if step_id == START_ID else stepcodes.ensure_step_code(cycle, step_id)


def _ensure_lane(lane: str) -> str:
	if not frappe.db.exists("Flowlane Lane Role", lane):
		frappe.get_doc({"doctype": "Flowlane Lane Role", "role_name": lane, "sort_order": 0}).insert(
			ignore_permissions=True
		)
	return lane


def _is_configured(doctype: str) -> bool:
	"""Configured = the site differs from standard: workflow, scripts, or user-made customizations."""
	return bool(workflows_for(doctype)) or any(user_customizations_for(doctype).values()) or _custom_code_touches(doctype)


def _custom_code_touches(doctype: str) -> bool:
	"""A custom app builds this document from code, or this document builds another (a Code edge from that app)."""
	return any(
		frappe.db.exists("Intel Transition", {"kind": "Code", "active": 1, "is_custom_app": 1, side: doctype})
		for side in ("from_doctype", "to_doctype")
	)


def user_customizations_for(doctype: str) -> dict:
	user_made = {"is_system_generated": 0}
	return {
		"workflows": len(workflows_for(doctype)),
		"server_scripts": frappe.db.count("Server Script", {"reference_doctype": doctype}),
		"client_scripts": frappe.db.count("Client Script", {"dt": doctype}),
		"custom_fields": frappe.db.count("Custom Field", {"dt": doctype, **user_made}),
		"property_setters": frappe.db.count("Property Setter", {"doc_type": doctype, **user_made}),
	}


def _ensure_connection(source: str, target: str, step: dict, variant: str, label: str, is_default: bool) -> int:
	doc = frappe.get_doc("Flowlane Map Step", source)
	if any(row.to_step == target for row in doc.connections):
		return 0
	doc.append(
		"connections",
		{
			"to_step": target,
			"label": None if is_default else label,
			"intel_transition": step["transition"],
			"intel_variant": variant,
			"intel_state": "Standard" if is_default else "Deviation",
		},
	)
	doc.save(ignore_permissions=True)
	return 1


def suggest_rules_and_roles(map: str) -> dict:
	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	doctypes = _map_doctypes(map)
	with intel_write():
		rules = _suggest_workflow_rules(map, doctypes) + _suggest_gate_rules(map, cycle)
		rows = _suggest_role_rows(map, doctypes, _lane_hints(cycle), nodes.NodeIndex(cycle).status_doctypes())
	return {"rules": rules, "role_rows": rows}


def _map_doctypes(map: str) -> list[str]:
	"""Distinct DocTypes of the map's steps (two sub-typed steps share one DocType's workflow and permissions)."""
	rows = frappe.get_all(
		"Flowlane Map Step",
		filters={"process_map": map, "erpnext_doctype": ["is", "set"]},
		pluck="erpnext_doctype",
		order_by="sequence asc",
	)
	return list(dict.fromkeys(rows))


def _step_for(map: str, doctype: str) -> str | None:
	"""The DocType's plain step; else (sub-typed only) its first step: DocType-level rules attach there."""
	name = frappe.db.get_value("Flowlane Map Step", {"process_map": map, "step_id": doctype})
	if name or doctype == START_ID:
		return name
	rows = frappe.get_all(
		"Flowlane Map Step", filters={"process_map": map, "erpnext_doctype": doctype}, pluck="name", order_by="sequence asc", limit=1
	)
	return rows[0] if rows else None


def _suggest_workflow_rules(map: str, doctypes: list[str]) -> int:
	created = 0
	for doctype in doctypes:
		for workflow in workflows_for(doctype):
			for t in workflow["transitions"]:
				if not t["condition"]:
					continue
				ref = f"{workflow['name']}: {t['state']} -> {t['action']} -> {t['next_state']}"
				parsed = t["parsed"] or {}
				created += _ensure_rule(
					map,
					ref,
					{
						"map_step": _step_for(map, doctype),
						"rule_type": "Approval",
						"plain_text": t["plain"] or t["condition"],
						"source": "Workflow",
						"machine_checkable": 1 if t["machine_checkable"] else 0,
						"rule_field": parsed.get("field"),
						"rule_op": parsed.get("op"),
						"rule_value": None if "value" not in parsed else str(parsed["value"]),
						"approving_lane": role_family(t["allowed"]) if t["allowed"] else None,
					},
				)
	return created


def _suggest_gate_rules(map: str, cycle: str) -> int:
	created = 0
	for gate in gate_states(cycle):
		text = f"{gate['plain_label']} (currently: {gate['current_value']})"
		created += _ensure_rule(
			map,
			gate["gate"],
			{
				"map_step": _step_for(map, gate["from"] if gate["from"] != NEW else "START"),
				"rule_type": "Setting",
				"plain_text": text,
				"source": "Setting",
				"machine_checkable": 0,
			},
		)
	return created


def _ensure_rule(map: str, ref: str, values: dict) -> int:
	if frappe.db.exists("Intel Rule", {"process_map": map, "source": values["source"], "source_ref": ref}):
		return 0
	frappe.get_doc({"doctype": "Intel Rule", "process_map": map, "source_ref": ref, **values}).insert(
		ignore_permissions=True
	)
	return 1


def _suggest_role_rows(map: str, doctypes: list[str], hints: dict, status_doctypes: set | None = None) -> int:
	"""`status_doctypes`: DocTypes whose statuses are steps (E3) also get Status Change rows (roles that may write)."""
	created = 0
	for doctype in doctypes:
		by_action = _perm_roles(doctype, doctype in (status_doctypes or ()))
		for action, roles in by_action.items():
			for lane, lane_roles in _group_by_family(roles).items():
				created += _ensure_role_row(map, lane, doctype, action, lane_roles)
		for workflow in workflows_for(doctype):
			allowed = sorted({t["allowed"] for t in workflow["transitions"] if t["allowed"]})
			for lane, lane_roles in _group_by_family(allowed).items():
				created += _ensure_role_row(map, lane, doctype, "Approve", lane_roles)
	return created


def _perm_roles(doctype: str, status_flow: bool = False) -> dict[str, list[str]]:
	rows = frappe.get_meta(doctype).permissions
	out = {}
	actions = (("Create", "create"), ("Submit", "submit"), ("Cancel", "cancel")) + ((("Status Change", "write"),) if status_flow else ())
	for action, perm in actions:
		roles = {r.role for r in rows if not r.get("permlevel") and r.get(perm)}
		out[action] = sorted(roles - {"System Manager", "Administrator", "All", "Guest"})
	return out


def _group_by_family(roles: list[str]) -> dict[str, list[str]]:
	groups: dict[str, list[str]] = {}
	for role in roles:
		groups.setdefault(role_family(role), []).append(role)
	return groups


def _ensure_role_row(map: str, lane: str, doctype: str, action: str, roles: list[str]) -> int:
	key = {"process_map": map, "lane": lane, "doctype_name": doctype, "action": action}
	if frappe.db.exists("Intel Role Matrix Row", key):
		return 0
	frappe.get_doc({"doctype": "Intel Role Matrix Row", **key, "frappe_roles": ", ".join(roles)}).insert(
		ignore_permissions=True
	)
	return 1
