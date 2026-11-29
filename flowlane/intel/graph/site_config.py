"""Site-specific facts layered on the extracted graph: lanes, workflows, markers, setting gates."""

import ast
import re

import frappe

IGNORED_ROLES = {"System Manager", "Administrator", "All", "Guest"}
UNASSIGNED = "Unassigned"
FAMILY_SUFFIX = re.compile(r"\s+(Master Manager|Manager|User|Master)$")
CONDITION_RE = re.compile(r"^doc\.(\w+)\s*(==|!=|>=|<=|>|<)\s*(.+)$")


def lane_for(doctype: str, hint: str | None) -> dict:
	"""Lane = the role family that submits the DocType (the hint breaks ties). A hint naming a family that only creates it
	wins over the submitters: the claimant files an Expense Claim, the approver only submits it (Employee lane, not
	Expense Approver). Members whose hint matches a submitter, or that have no hint, are unaffected."""
	if hint:
		creators = _roles_with_perm(doctype, "create")
		submitters = _roles_with_perm(doctype, "submit")
		match = [r for r in creators if role_family(r).lower() == hint.lower()]
		if match and not any(role_family(r).lower() == hint.lower() for r in submitters):
			return {"lane": role_family(match[0]), "roles": creators, "source": "create"}
	for perm, source in (("submit", "submit"), ("create", "create")):
		roles = _roles_with_perm(doctype, perm)
		if roles:
			return {"lane": role_family(_pick_role(roles, hint)), "roles": roles, "source": source}
	return {"lane": hint or UNASSIGNED, "roles": [], "source": "hint"}


def _roles_with_perm(doctype: str, perm: str) -> list[str]:
	# Meta swaps in Custom DocPerm when the site has customised permissions
	rows = frappe.get_meta(doctype).permissions
	roles = {r.role for r in rows if not r.get("permlevel") and r.get(perm)}
	return sorted(roles - IGNORED_ROLES)


def role_family(role: str) -> str:
	"""'Purchase Manager' -> 'Purchase'; 'Stock Master Manager' -> 'Stock'."""
	return FAMILY_SUFFIX.sub("", role).strip() or role


def _pick_role(roles: list[str], hint: str | None) -> str:
	if hint:
		for role in roles:
			if role_family(role).lower() == hint.lower():
				return role
	return roles[0]


def workflows_for(doctype: str) -> list[dict]:
	names = frappe.get_all("Workflow", filters={"document_type": doctype, "is_active": 1}, pluck="name")
	return [_workflow(frappe.get_doc("Workflow", name), doctype) for name in sorted(names)]


def _workflow(workflow, doctype: str) -> dict:
	return {
		"name": workflow.name,
		"states": [row.state for row in workflow.states],
		"transitions": [_transition(row, doctype) for row in workflow.transitions],
	}


def _transition(row, doctype: str) -> dict:
	parsed = parse_condition(row.condition, doctype)
	return {
		"state": row.state,
		"action": row.action,
		"next_state": row.next_state,
		"allowed": row.allowed,
		"condition": row.condition,
		"plain": parsed["plain"] if parsed else None,
		"machine_checkable": parsed is not None,
		"parsed": parsed["parsed"] if parsed else None,
	}


def parse_condition(condition: str | None, doctype: str) -> dict | None:
	match = CONDITION_RE.match((condition or "").strip())
	if not match:
		return None
	field, op, raw = match.groups()
	try:
		value = ast.literal_eval(raw.strip())
	except (ValueError, SyntaxError):
		return None
	meta = frappe.get_meta(doctype)
	label = meta.get_label(field) if meta.has_field(field) else field
	return {"parsed": {"field": field, "op": op, "value": value}, "plain": f"{label} {op} {value}"}


def markers_for(doctype: str) -> dict:
	events = frappe.get_hooks("doc_events").get(doctype) or {}
	return {
		"custom_fields": frappe.db.count("Custom Field", {"dt": doctype}),
		"property_setters": frappe.db.count("Property Setter", {"doc_type": doctype}),
		"server_scripts": frappe.db.count("Server Script", {"reference_doctype": doctype}),
		"client_scripts": frappe.db.count("Client Script", {"dt": doctype}),
		"print_formats": frappe.db.count("Print Format", {"doc_type": doctype}),
		"doc_events": sorted(events),
	}


def gate_states(cycle: str) -> list[dict]:
	members = set(frappe.get_all("Intel Cycle Member", filters={"parent": cycle}, pluck="member_doctype"))
	members.add("__new__")
	gates = frappe.get_all(
		"Intel Setting Gate",
		fields=["name", "settings_doctype", "fieldname", "value", "effect", "from_doctype", "to_doctype", "plain_label"],
		order_by="name asc",
	)
	return [
		_gate_state(gate)
		for gate in gates
		if gate.from_doctype in members and gate.to_doctype in members
	]


def _gate_state(gate) -> dict:
	current = _current_value(gate.settings_doctype, gate.fieldname)
	if current is None and not _setting_exists(gate.settings_doctype, gate.fieldname):
		# unreadable setting: unknown, never evidence that the path is blocked
		return {**_gate_base(gate), "current_value": None, "open": None}
	matches = str(current if current is not None else "") == str(gate.value)
	return {
		**_gate_base(gate),
		"current_value": current,
		"open": matches if gate.effect == "Opens" else not matches,
	}


def _gate_base(gate) -> dict:
	return {
		"gate": gate.name,
		"from": gate.from_doctype,
		"to": gate.to_doctype,
		"effect": gate.effect,
		"plain_label": gate.plain_label,
	}


def _setting_exists(settings_doctype: str, fieldname: str) -> bool:
	try:
		return bool(frappe.get_meta(settings_doctype).has_field(fieldname))
	except frappe.DoesNotExistError:
		return False


def _current_value(settings_doctype: str, fieldname: str):
	try:
		return frappe.db.get_single_value(settings_doctype, fieldname)
	except (frappe.ValidationError, frappe.db.ProgrammingError):
		frappe.log_error(title=f"Intel gate setting unreadable: {settings_doctype}.{fieldname}")
		return None
