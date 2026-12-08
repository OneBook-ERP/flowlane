"""Clone a To-Be design to another company in the same cycle."""

import json

import frappe
from frappe.utils.synchronization import filelock

from flowlane.intel.design.generate import _create_map, _existing_map
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import ids
from flowlane.intel.register.stepcodes import assign_design_codes

APPROVAL_RESET = {"approval_status": "Proposed", "approved_by": None, "approved_on": None, "approval_comment": None}
GAP_RESET = {"status": "Open", "owner_user": None, "verified_by": None, "verified_on": None, "evidence": None}


def clone_design(map: str, company: str) -> str:
	source = frappe.get_doc("Flowlane Process Map", map)
	cycle = source.intel_cycle
	if source.intel_role != "To-Be Design" or source.intel_archived:
		frappe.throw("Only an active To-Be Design map can be cloned")
	with filelock(f"intel_tobe_{frappe.scrub(cycle)}_{frappe.scrub(company)}", timeout=30):
		if _existing_map(cycle, company):
			frappe.throw(f"A design for {cycle} / {company} already exists")
		if frappe.db.exists("Intel Requirement", {"process_map": map}):
			ids.client_code(company)  # requirements are re-IDed under the target's code: say so before copying anything
		with intel_write():
			new_map = _create_map(cycle, company, json.loads(source.intel_variants or "[]"))
			if source.intel_catalog_version:  # the copy keeps the catalog its content came from
				frappe.db.set_value("Flowlane Process Map", new_map, "intel_catalog_version", source.intel_catalog_version, update_modified=False)
			step_map = _clone_steps(map, new_map)
			_clone_gaps(map, new_map, step_map)
			_clone_plain(map, new_map, step_map, "Intel Rule")
			_clone_plain(map, new_map, step_map, "Intel Role Matrix Row")
			_clone_plain(map, new_map, step_map, "Intel Scope Item")
			_clone_plain(map, new_map, step_map, "Intel Context Item")  # §1 is stage-A content
			_clone_plain(map, new_map, step_map, "Intel Decision")
			_clone_choices(map, new_map)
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
	"""Requirements get new IDs under the target company's client code; their elements new G-IDs and a fresh approval.
	Rows from before the register (no requirement) are copied as before."""
	req_map = {}
	for name in frappe.get_all("Intel Requirement", filters={"process_map": map}, pluck="name", order_by="seq asc"):
		copy = frappe.copy_doc(frappe.get_doc("Intel Requirement", name))
		copy.update({"process_map": new_map, "map_step": step_map.get(copy.map_step), "last_gap_no": 0})
		copy.update({f: None for f in ("req_id", "seq", "client_code", "cycle", "company", "lane")})
		req_map[name] = copy.insert(ignore_permissions=True).name
	for name in frappe.get_all("Intel Gap", filters={"process_map": map, "status": ["!=", "Withdrawn"]}, pluck="name", order_by="creation asc"):
		copy = frappe.copy_doc(frappe.get_doc("Intel Gap", name))
		copy.process_map = new_map
		copy.map_step = step_map.get(copy.map_step)
		copy.update(GAP_RESET)
		if copy.requirement:
			copy.requirement = req_map[copy.requirement]
			copy.update({"gap_id": None, **APPROVAL_RESET})
		copy.insert(ignore_permissions=True)


def _clone_choices(map: str, new_map: str) -> None:
	"""§5 setting choices carry over as proposals: the target client has not confirmed them (retired settings are left).
	Each keeps the recommendation it was decided against, so the copy matches the catalog version it records (M15). A
	field the target company already decided is shared, not copied (I1)."""
	from flowlane.intel.catalog import settings

	live = set(frappe.get_all("Intel Setting Item", filters={"retired": 0}, pluck="name"))
	target = frappe.db.get_value("Flowlane Process Map", new_map, "intel_company")
	have = set(settings.company_choices(target))
	for row in settings.snapshot_source(map):
		source = frappe.get_doc("Intel Setting Choice", row)
		if source.setting_item not in live or (source.settings_doctype, source.fieldname) in have:
			continue
		doc = frappe.get_doc(
			{"doctype": "Intel Setting Choice", "process_map": new_map, "setting_item": source.setting_item, "chosen_value": source.chosen_value, "reason": source.reason}
		)
		doc.flags.draft = True  # nobody at the target decided it yet
		doc.flags.keep_recommendation = source.recommended_value
		try:
			doc.insert(ignore_permissions=True)
		except frappe.ValidationError:  # the catalog moved since: the target decides afresh
			frappe.clear_last_message()


def _clone_plain(map: str, new_map: str, step_map: dict, doctype: str, overrides: dict | None = None) -> None:
	for name in frappe.get_all(doctype, filters={"process_map": map}, pluck="name"):
		copy = frappe.copy_doc(frappe.get_doc(doctype, name))
		copy.process_map = new_map
		if copy.get("map_step"):
			copy.map_step = step_map.get(copy.map_step)
		copy.update(overrides or {})
		copy.insert(ignore_permissions=True)
