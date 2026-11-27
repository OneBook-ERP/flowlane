"""Conformance checks of a case against the pack in force: paths, roles, approvals. Exceptions upsert by fingerprint.

Decisions (see task-5 report):
- Path: matched by (from_doctype, to_doctype, kind) pairs, never by transition fingerprint (ruling R18). `__new__`
  entries (Manual) are designed when the doctype is an entry point of the design (no inbound connection) or the design
  has an explicit start connection into it. Same-doctype Return/Amend links are rework loops, not path deviations.
- Role: Created/Amended -> Create, Submitted -> Submit, Cancelled -> Cancel; lane = the event's recorded lane, else the
  user's Intel User Lane valid at the event time. Administrator/Guest events are ignored (not a business user).
- Approval: the target state is not in the snapshot (source_ref is clone-unstable and excluded), so it is read from the
  active Workflow's transition whose condition equals the rule.
- Re-runs never touch status/justification/review fields; exceptions no longer produced are kept (no duplicate rows).
"""

import json
import operator

import frappe
import frappe.utils

from flowlane.intel.govern.cases import CASE, NEW, Graph, case_ctx
from flowlane.intel.govern.keys import fingerprint
from flowlane.intel.graph import site_config

EXCEPTION = "Intel Exception"
ACTIONS = {"Created": "Create", "Amended": "Create", "Submitted": "Submit", "Cancelled": "Cancel"}
IGNORED_USERS = ("Administrator", "Guest")
REWORK_KINDS = ("Return", "Amend")
OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq, "=": operator.eq, "!=": operator.ne}
START_IDS = ("START", NEW)


def run_checks(cycle: str, since: str | None = None, company: str | None = None) -> dict:
	graph = Graph(cycle)
	filters = {"cycle": cycle, "status": "Measured"}
	if company:
		filters["company"] = company
	if since:
		filters["modified"] = [">=", since]
	stats = {"cases": 0, "conforming": 0, "exceptions_new": 0, "exceptions_existing": 0, "by_type": {}}
	snapshots: dict = {}
	for name in frappe.get_all(CASE, filters=filters, pluck="name", order_by="name asc", limit_page_length=0):
		case = frappe.get_doc(CASE, name)
		if case.pack not in snapshots:
			snapshots[case.pack] = json.loads(frappe.db.get_value("Intel Signed Pack", case.pack, "snapshot") or "{}")
		_check_case(case, case_ctx(graph, case), snapshots[case.pack], stats)
	return stats


def _check_case(case, ctx, snapshot: dict, stats: dict) -> None:
	paths, roles, approvals = check_paths(ctx, snapshot), check_roles(ctx, snapshot), check_approvals(ctx, snapshot)
	found = paths + roles + approvals
	for exc in found:
		created = _upsert_exception(case, exc)
		stats["exceptions_new" if created else "exceptions_existing"] += 1
		stats["by_type"][exc["exception_type"]] = stats["by_type"].get(exc["exception_type"], 0) + 1
	case.path_ok, case.roles_ok, case.approvals_ok = (int(not paths), int(not roles), int(not approvals))
	case.conforms = int(not found)
	case.deviations = json.dumps([{k: e[k] for k in ("exception_type", "ref_doctype", "ref_name", "actual")} for e in found])
	case.notes = "\n".join(approval_notes(snapshot)) or None
	case.save(ignore_permissions=True)
	stats["cases"] += 1
	stats["conforming"] += case.conforms


# ------------------------------------------------------------------ paths


def check_paths(case, snapshot: dict) -> list[dict]:
	designed = {(c["from"], c["to"], c["kind"]) for c in snapshot.get("connections", [])}
	doc_of = {s["step_id"]: s["doctype"] for s in snapshot.get("steps", []) if s.get("doctype")}
	pairs = {(doc_of.get(a), doc_of.get(b), kind) for a, b, kind in designed}
	targets = {b for _, b, _ in pairs}
	starts = {doc_of.get(c["to"]) for c in snapshot.get("connections", []) if c["from"] in START_IDS}
	entries = ({s for s in doc_of.values()} - targets) | starts
	out = []
	for from_dt, to_dt, kind, from_name, to_name in case.used:
		if from_dt == NEW:
			if to_dt in entries:
				continue
			label, expected = f"(new) -> {to_dt} (Manual)", _expected_into(pairs, to_dt)
			actual = f"{to_dt} {to_name} created without an upstream document"
		else:
			if kind in REWORK_KINDS and from_dt == to_dt:
				continue
			if (from_dt, to_dt, kind) in pairs:
				continue
			label, expected = f"{from_dt} -> {to_dt} ({kind})", _expected_into(pairs, to_dt)
			actual = f"{from_dt} {from_name} -> {to_dt} {to_name} ({kind})"
		out.append(_exc(case, "Path", to_dt, to_name, label, expected, actual, key=label))
	return out


def _expected_into(pairs: set, doctype: str) -> str:
	into = sorted(f"{a} -> {b} ({k})" for a, b, k in pairs if b == doctype and a)
	return "Designed: " + (", ".join(into) if into else f"no transition into {doctype}")


# ------------------------------------------------------------------ roles


def check_roles(case, snapshot: dict) -> list[dict]:
	allowed: dict = {}
	for r in snapshot.get("roles", []):
		allowed.setdefault((r["doctype_name"], r["action"]), set()).add(r["lane"])
	lanes = _user_lanes()
	grouped: dict = {}
	for ev in _events(case.docs, tuple(ACTIONS)):
		action = ACTIONS[ev.event]
		if ev.user in IGNORED_USERS or (ev.ref_doctype, action) not in allowed:
			continue
		lane = ev.lane or _lane_at(lanes, ev.user, ev.company or case.company, ev.ts)
		if lane in allowed[(ev.ref_doctype, action)]:
			continue
		grouped.setdefault((ev.ref_doctype, ev.ref_name, ev.user, lane), []).append((action, ev.ts, allowed[(ev.ref_doctype, action)]))
	return [_role_exc(case, key, rows) for key, rows in sorted(grouped.items(), key=lambda kv: str(kv[0]))]


def _role_exc(case, key, rows) -> dict:
	doctype, name, user, lane = key
	acts = sorted({a for a, _, _ in rows})
	expected = "; ".join(f"{a}: {', '.join(sorted(next(l for x, _, l in rows if x == a)))}" for a in acts)
	who = f"{user} ({lane})" if lane else f"{user} (no lane: unmapped user)"
	exc = _exc(case, "Role", doctype, name, f"{', '.join(acts)} by {user}", expected, f"{who} did {', '.join(acts)} on {doctype} {name}", key=user)
	exc.update(user=user, lane=lane, ts=min(ts for _, ts, _ in rows))
	return exc


def _user_lanes() -> list:
	return frappe.get_all("Intel User Lane", fields=["user", "lane", "company", "valid_from"], limit_page_length=0)


def _lane_at(lanes: list, user: str, company: str | None, ts) -> str | None:
	day = frappe.utils.getdate(ts)
	fits = [
		r for r in lanes
		if r.user == user and (not r.company or r.company == company) and (not r.valid_from or r.valid_from <= day)
	]
	return max(fits, key=lambda r: str(r.valid_from or ""))["lane"] if fits else None


# ------------------------------------------------------------------ approvals


def check_approvals(case, snapshot: dict) -> list[dict]:
	steps = {s["step_id"]: s["doctype"] for s in snapshot.get("steps", [])}
	lanes = _user_lanes()
	out = []
	for rule in _checkable_rules(snapshot):
		doctype = steps.get(rule["step_id"])
		state = _approval_state(doctype, rule)
		names = [n for d, n in case.docs if d == doctype]
		if not (doctype and state and names):
			continue
		for name, value in _values(doctype, names, rule["rule_field"]).items():
			if _meets(value, rule):
				exc = _approval_exc(case, doctype, name, state, rule, lanes)
				if exc:
					out.append(exc)
	return out


def approval_notes(snapshot: dict) -> list[str]:
	return [
		f"approval not checked: {r['plain_text']}"
		for r in snapshot.get("rules", [])
		if r.get("rule_type") == "Approval" and not r.get("machine_checkable")
	]


def _checkable_rules(snapshot: dict) -> list:
	return [
		r for r in snapshot.get("rules", [])
		if r.get("rule_type") == "Approval" and r.get("machine_checkable") and r.get("rule_field") and r.get("rule_op") in OPS
	]


def _approval_state(doctype: str | None, rule: dict) -> str | None:
	"""next_state of the Workflow transition carrying this rule's condition (document: not stored in the snapshot)."""
	if not doctype:
		return None
	for workflow in site_config.workflows_for(doctype):
		for t in workflow["transitions"]:
			p = t["parsed"] or {}
			if (p.get("field"), p.get("op"), str(p.get("value"))) == (rule["rule_field"], rule["rule_op"], str(rule["rule_value"])):
				return t["next_state"]
	return None


def _values(doctype: str, names: list, fieldname: str) -> dict:
	rows = frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["name", fieldname], limit_page_length=0)
	return {r.name: r[fieldname] for r in rows}


def _meets(value, rule: dict) -> bool:
	try:
		return OPS[rule["rule_op"]](float(value or 0), float(rule["rule_value"]))
	except (TypeError, ValueError):
		return OPS[rule["rule_op"]](str(value), str(rule["rule_value"]))


def _approval_exc(case, doctype: str, name: str, state: str, rule: dict, lanes: list) -> dict | None:
	events = _events([(doctype, name)], ("Submitted", "State Changed"))
	submitted = [e.ts for e in events if e.event == "Submitted"]
	if not submitted:
		return None  # never submitted: nothing to approve yet
	cutoff = min(submitted)
	approvals = [e for e in events if e.event == "State Changed" and e.workflow_state == state]
	lane_of = lambda e: e.lane or _lane_at(lanes, e.user, e.company or case.company, e.ts)  # noqa: E731
	right = [e for e in approvals if lane_of(e) == rule["approving_lane"]]
	if any(e.ts <= cutoff for e in right):
		return None
	if not approvals:
		actual = f"{doctype} {name} submitted without reaching '{state}'"
	elif not right:
		who = ", ".join(sorted({f"{e.user} ({lane_of(e) or 'no lane'})" for e in approvals}))
		actual = f"'{state}' set by {who}, not lane {rule['approving_lane']}"
	else:
		actual = f"'{state}' set by lane {rule['approving_lane']} only after submit"
	expected = f"{rule['rule_field']} {rule['rule_op']} {rule['rule_value']}: '{state}' by lane {rule['approving_lane']} before submit"
	exc = _exc(case, "Approval", doctype, name, f"-> {state}", expected, actual, key=f"{rule['rule_field']}{rule['rule_op']}{rule['rule_value']}")
	exc["ts"] = cutoff
	sub = next((e for e in events if e.event == "Submitted"), None)
	if sub:
		exc.update(user=sub.user, lane=lane_of(sub))
	return exc


# ------------------------------------------------------------------ shared


def _events(docs: list, kinds: tuple):
	by_dt: dict = {}
	for doctype, name in docs:
		by_dt.setdefault(doctype, []).append(name)
	rows = []
	for doctype, names in by_dt.items():
		rows += frappe.get_all(
			"Intel Event",
			filters={"ref_doctype": doctype, "ref_name": ["in", names], "event": ["in", list(kinds)]},
			fields=["ref_doctype", "ref_name", "event", "ts", "user", "lane", "company", "workflow_state"],
			order_by="ts asc",
			limit_page_length=0,
		)
	return rows


def _exc(case, kind: str, ref_doctype: str, ref_name: str, transition: str, expected: str, actual: str, key: str) -> dict:
	return {
		"exception_type": kind,
		"ref_doctype": ref_doctype,
		"ref_name": ref_name,
		"transition": transition,
		"expected": expected,
		"actual": actual,
		"key": key,
		"user": None,
		"lane": None,
		"ts": None,
	}


def _upsert_exception(case, exc: dict) -> bool:
	"""Insert, or refresh the descriptive fields of, the exception with this fingerprint. True when inserted."""
	fp = fingerprint(case.name, exc["exception_type"], exc["ref_doctype"], exc["ref_name"], exc["transition"] or exc["expected"])  # as the doctype's validate()
	fields = {k: exc[k] for k in ("transition", "expected", "actual", "user", "lane", "ts")}
	name = frappe.db.get_value(EXCEPTION, {"fingerprint": fp})
	if name:
		frappe.db.set_value(EXCEPTION, name, fields, update_modified=False)  # never status/justification/reviewed_*
		return False
	frappe.get_doc(
		{
			"doctype": EXCEPTION,
			"pack": case.pack,
			"company": case.company,
			"case": case.name,
			"exception_type": exc["exception_type"],
			"ref_doctype": exc["ref_doctype"],
			"ref_name": exc["ref_name"],
			"status": "Unreviewed",
			"fingerprint": fp,
			**fields,
		}
	).insert(ignore_permissions=True)
	return True
