"""Clone a To-Be design to another company in the same cycle."""

import json

import frappe
from frappe.utils.synchronization import filelock

from flowlane.intel.design.generate import _create_map, _existing_map
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register.stepcodes import assign_design_codes

GAP_RESET = {"status": "Open", "owner_user": None, "verified_by": None, "verified_on": None, "evidence": None}


def clone_design(map: str, company: str) -> str:
	source = frappe.get_doc("Flowlane Process Map", map)
	cycle = source.intel_cycle
	if source.intel_role != "To-Be Design" or source.intel_archived:
		frappe.throw("Only an active To-Be Design map can be cloned")
	with filelock(f"intel_tobe_{frappe.scrub(cycle)}_{frappe.scrub(company)}", timeout=30):
		if _existing_map(cycle, company):
			frappe.throw(f"A design for {cycle} / {company} already exists")
		with intel_write():
			new_map = _create_map(cycle, company, json.loads(source.intel_variants or "[]"))
			step_map = _clone_steps(map, new_map)
			_clone_gaps(map, new_map, step_map)
			_clone_plain(map, new_map, step_map, "Intel Rule")
			_clone_plain(map, new_map, step_map, "Intel Role Matrix Row")
			_clone_plain(map, new_map, step_map, "Intel Scope Item")
			assign_design_codes(new_map)  # codes are copied with the steps; this only fills steps that had none
		return new_map


def _clone_steps(map: str, new_map: str) -> dict[str, str]:
	old_names = frappe.get_all("Flowlane Map Step", filters={"process_map": map}, pluck="name", order_by="sequence asc")
	step_map, connections = {}, {}
	for name in old_names:
		old = frappe.get_doc("Flowlane Map Step", name)
		connections[name] = [row.as_dict() for row in old.connections]
		copy = frappe.copy_doc(old)
		copy.process_map = new_map
		copy.set("connections", [])
		step_map[name] = copy.insert(ignore_permissions=True).name
	for old_name, rows in connections.items():
		if not rows:
			continue
		doc = frappe.get_doc("Flowlane Map Step", step_map[old_name])
		for row in rows:
			doc.append("connections", {**_connection_values(row), "to_step": step_map[row["to_step"]]})
		doc.save(ignore_permissions=True)
	return step_map


def _connection_values(row: dict) -> dict:
	keys = ("label", "condition", "intel_transition", "intel_variant", "intel_state", "intel_override")
	return {k: row.get(k) for k in keys}


def _clone_gaps(map: str, new_map: str, step_map: dict) -> None:
	_clone_plain(map, new_map, step_map, "Intel Gap", GAP_RESET)


def _clone_plain(map: str, new_map: str, step_map: dict, doctype: str, overrides: dict | None = None) -> None:
	for name in frappe.get_all(doctype, filters={"process_map": map}, pluck="name"):
		copy = frappe.copy_doc(frappe.get_doc(doctype, name))
		copy.process_map = new_map
		if copy.get("map_step"):
			copy.map_step = step_map.get(copy.map_step)
		copy.update(overrides or {})
		copy.insert(ignore_permissions=True)
