"""Conformance checks of a case against the pack in force: paths, roles, approvals. Exceptions upsert by fingerprint.

Decisions (see task-5 report):
- Path: matched by (from node, to node, kind) pairs, never by transition fingerprint (ruling R18). A node is the
  DocType, or DocType·sub-type for a sub-typed step (snapshot step `subtype`; older snapshots have none). `__new__`
  entries (Manual) are designed when the node is an entry point of the design (no inbound connection) or the design
  has an explicit start connection into it. Same-doctype Return/Amend links are rework loops, not path deviations.
- Role: Created/Amended -> Create, Submitted -> Submit, Cancelled -> Cancel; lane = the event's recorded lane, else the
  user's Intel User Lane valid at the event time. Administrator/Guest events are ignored (not a business user).
- Approval: target state = the rule's frozen `approval_state` (snapshot); older packs lack it, so it falls back to the
  active Workflow's transition with the same condition and the case gets a note. Unresolvable: rule skipped + note.
- One exception per document + type + detail (not per case); the row keeps the last case that produced it. Re-runs never
  touch status/justification/review fields; exceptions the latest run no longer produces are flagged `stale`.
"""

import json
import operator

import frappe
import frappe.utils

from flowlane.intel import nodes
from flowlane.intel.govern.cases import CASE, NEW, Graph, case_ctx
from flowlane.flowlane_intel.doctype.intel_exception.intel_exception import exception_fingerprint
from flowlane.intel.graph import site_config

EXCEPTION = "Intel Exception"
ACTIONS = {"Created": "Create", "Amended": "Create", "Submitted": "Submit", "Cancelled": "Cancel"}
IGNORED_USERS = ("Administrator", "Guest")
STATUS_ACTION = "Status Change"  # role-matrix action of a status move (E3)
REWORK_KINDS = ("Return", "Amend")
# Forward "creation link" kinds: a pair a design draws as one of them is designed under any of them (a pair can be
# reachable by both a Mapper and a Header Link; the kind stored on the case is mining's priority, not the designer's).
# A custom app's Code edge creates the next document too, so a design that draws the pair as a Mapper covers it.
CREATION_KINDS = ("Mapper", "Header Link", "Code")
OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq, "=": operator.eq, "!=": operator.ne}
START_IDS = ("START", NEW)
# Approvals an app keeps in a field instead of a Workflow (HRMS: Expense Claim.approval_status). Only a Workflow rule frozen
# in the signed design is checked; without one the case gets a note, never an exception.
FIELD_APPROVALS = {"Expense Claim": "approval_status"}


def run_checks(cycle: str, since: str | None = None, company: str | None = None, cases: list | None = None, graph=None) -> dict:
	"""Check the measured cases of the cycle: those named in `cases`, else those (re)built on/after `since` (verdicts never touch `modified`), else all.
	`graph`: the mining run's cases.Graph, shared with build_cases and compute_stats."""
	graph = graph or Graph(cycle)
	filters = {"cycle": cycle, "status": "Measured"}
	if company:
		filters["company"] = company
	if cases is not None:
		filters["name"] = ["in", cases or [""]]
	elif since:
		filters["modified"] = [">=", since]
	stats = {"cases": 0, "conforming": 0, "exceptions_new": 0, "exceptions_existing": 0, "stale": 0, "by_type": {}}
	snapshots: dict = {}
	produced: set = set()
	frappe.local.intel_checks_cache = {}  # workflows and user lanes are read once per run
	try:
		system = graph.membership.index.system_booked()
		names = frappe.get_all(CASE, filters=filters, pluck="name", order_by="name asc", limit_page_length=0)
		def snap_of(pack):
			if pack not in snapshots:
				snapshots[pack] = json.loads(frappe.db.get_value("Intel Signed Pack", pack, "snapshot") or "{}")
			return snapshots[pack]

		for name in names:
			case = frappe.get_doc(CASE, name)
			_check_case(case, case_ctx(graph, case), snap_of(case.pack), stats, produced, system, snap_of)
		stats["stale"] = _mark_stale(names, produced)
	finally:
		frappe.local.intel_checks_cache = None
	return stats


def _cached(key: str, load):
	cache = getattr(frappe.local, "intel_checks_cache", None)
	if cache is None:
		return load()
	if key not in cache:
		cache[key] = load()
	return cache[key]


def _check_case(case, ctx, snapshot: dict, stats: dict, produced: set, system: set | None = None, snap_of=None) -> None:
	if ctx.timed and snap_of:  # E3: each step under the pack in force when it happened
		from flowlane.intel.govern.timed_checks import check_timed

		paths, roles = check_timed(case, ctx, snapshot, system, snap_of)
	else:
		paths, roles = check_paths(ctx, snapshot), check_roles(ctx, snapshot, system)
	approvals = check_approvals(ctx, snapshot)
	found = paths + roles + approvals
	for exc in found:
		fp, created = _upsert_exception(case, exc)
		produced.add(fp)
		stats["exceptions_new" if created else "exceptions_existing"] += 1
		stats["by_type"][exc["exception_type"]] = stats["by_type"].get(exc["exception_type"], 0) + 1
	verdict = {
		"path_ok": int(not paths),
		"roles_ok": int(not roles),
		"approvals_ok": int(not approvals),
		"conforms": int(not found),
		"deviations": json.dumps([{k: e[k] for k in ("exception_type", "ref_doctype", "ref_name", "actual")} for e in found]),
		"notes": "\n".join(dict.fromkeys(approval_notes(snapshot) + ctx.notes)) or None,
	}
	frappe.db.set_value(CASE, case.name, verdict, update_modified=False)  # `modified` marks "rebuilt", so the next run does not recheck this case
	stats["cases"] += 1
	stats["conforming"] += verdict["conforms"]


def _mark_stale(case_names: list, produced: set) -> int:
	"""Exceptions of the checked cases that this run did not produce are stale; produced ones are live again."""
	stale = 0
	for chunk in [case_names[i : i + 500] for i in range(0, len(case_names), 500)]:
		for row in frappe.get_all(EXCEPTION, filters={"case": ["in", chunk]}, fields=["name", "fingerprint", "stale"], limit_page_length=0):
			flag = int(row.fingerprint not in produced)
			stale += flag
			if flag != row.stale:
				frappe.db.set_value(EXCEPTION, row.name, "stale", flag, update_modified=False)
	return stale


# ------------------------------------------------------------------ paths


def step_nodes(snapshot: dict) -> dict:
	"""step_id -> node id of the snapshot's DocType steps."""
	return {s["step_id"]: nodes.node_id(s["doctype"], s.get("subtype")) for s in snapshot.get("steps", []) if s.get("doctype")}


def check_paths(case, snapshot: dict) -> list[dict]:
	designed = {(c["from"], c["to"], c["kind"]) for c in snapshot.get("connections", [])}
	node_of = step_nodes(snapshot)
	shown = {(node_of.get(a), node_of.get(b), kind) for a, b, kind in designed}  # as designed, for the exception text
	pairs = {(a, b, _family(kind)) for a, b, kind in shown}  # for matching
	targets = {b for _, b, _ in pairs}
	starts = {node_of.get(c["to"]) for c in snapshot.get("connections", []) if c["from"] in START_IDS}
	entries = (set(node_of.values()) - targets) | starts
	label = nodes.label
	out = []
	for from_node, to_node, kind, from_name, to_name in case.used:
		to_dt = nodes.split(to_node)[0]
		if from_node == NEW:
			if to_node in entries:
				continue
			text, expected = f"(new) -> {label(to_node)} (Manual)", _expected_into(shown, to_node)
			actual = f"{label(to_node)} {to_name} created without an upstream document"
		else:
			if kind in REWORK_KINDS and nodes.split(from_node)[0] == to_dt:
				continue
			if (from_node, to_node, _family(kind)) in pairs:
				continue
			text, expected = f"{label(from_node)} -> {label(to_node)} ({kind})", _expected_into(shown, to_node)
			actual = f"{label(from_node)} {from_name} -> {label(to_node)} {to_name} ({kind})"
		out.append(_exc(case, "Path", to_dt, to_name, text, expected, actual, key=text))
	return out


def _family(kind: str) -> str:
	return CREATION_KINDS[0] if kind in CREATION_KINDS else kind


def _expected_into(pairs: set, node: str) -> str:
	into = sorted(f"{nodes.label(a)} -> {nodes.label(b)} ({k})" for a, b, k in pairs if b == node and a)
	return "Designed: " + (", ".join(into) if into else f"no transition into {nodes.label(node)}")


# ------------------------------------------------------------------ roles


def check_roles(case, snapshot: dict, system_nodes: set | None = None) -> list[dict]:
	"""`system_nodes`: nodes the application books by itself inside another step (Intel Cycle Member `system_booked`, e.g.
	the payroll accrual journal, submitted in the HR user's slip-submission request). Their events are not role-checked;
	the case notes the skip so it stays visible."""
	system_nodes = system_nodes or set()
	allowed: dict = {}
	for r in snapshot.get("roles", []):
		allowed.setdefault((r["doctype_name"], r["action"]), set()).add(r["lane"])
	lanes = _user_lanes()
	grouped: dict = {}
	booked = {d for d in case.docs if _node(case, d) in system_nodes}
	for node in sorted({_node(case, d) for d in booked}):
		_note(case, f"role not checked: {nodes.label(node)} is booked by the system inside another step")
	for ev in _events([d for d in case.docs if d not in booked], tuple(ACTIONS)):
		action = ACTIONS[ev.event]
		if ev.user in IGNORED_USERS or (ev.ref_doctype, action) not in allowed:
			continue
		lane = ev.lane or _lane_at(lanes, ev.user, ev.company or case.company, ev.ts)
		if lane in allowed[(ev.ref_doctype, action)]:
			continue
		grouped.setdefault((ev.ref_doctype, ev.ref_name, ev.user, lane, action), []).append((ev.ts, allowed[(ev.ref_doctype, action)]))
	_check_moves(case, allowed, lanes, grouped)
	return [_role_exc(case, key, rows) for key, rows in sorted(grouped.items(), key=lambda kv: str(kv[0]))]


def _check_moves(case, allowed: dict, lanes: list, grouped: dict) -> None:
	"""Status moves (E3) as action Status Change, by the log row's user; unlogged moves have no known user (noted)."""
	for doctype, name, _a, b, ts, user, logged in getattr(case, "moves", None) or []:
		if not logged:
			_note(case, f"role not checked: {nodes.label(b)} was set without a status log row")
			continue
		key = (doctype, STATUS_ACTION)
		if user in IGNORED_USERS or key not in allowed:
			continue
		lane = _lane_at(lanes, user, case.company, ts)
		if lane not in allowed[key]:
			grouped.setdefault((doctype, name, user, lane, STATUS_ACTION), []).append((ts, allowed[key]))


def _role_exc(case, key, rows) -> dict:
	doctype, name, user, lane, action = key
	expected = f"{action}: {', '.join(sorted(rows[0][1]))}"
	who = f"{user} ({lane})" if lane else f"{user} (no lane: unmapped user)"
	exc = _exc(case, "Role", doctype, name, f"{action} by {user}", expected, f"{who} did {action} on {doctype} {name}", key=user)
	exc.update(user=user, lane=lane, ts=min(ts for ts, _ in rows))
	return exc


def _user_lanes() -> list:
	return _cached("lanes", _load_user_lanes)


def _load_user_lanes() -> list:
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
	node_of = step_nodes(snapshot)
	lanes = _user_lanes()
	out = []
	for rule in _checkable_rules(snapshot):
		doctype = steps.get(rule["step_id"])
		# a Workflow rule binds the whole DocType; a consultant's rule on a sub-typed step binds that sub-type only
		node = doctype if rule.get("source") == "Workflow" else node_of.get(rule["step_id"])
		names = [d[1] for d in case.docs if d[0] == doctype and node in (doctype, _node(case, d))]
		if not (doctype and names):
			continue
		state = _approval_state(doctype, rule)
		if not state:
			_note(case, f"approval not checked: no approval state found for '{rule.get('plain_text')}'")
			continue
		if not rule.get("approval_state"):
			_note(case, "approval state read from current workflow")
		for name, value in _values(doctype, names, rule["rule_field"]).items():
			if _meets(value, rule):
				exc = _approval_exc(case, doctype, name, state, rule, lanes)
				if exc:
					out.append(exc)
	_note_field_approvals(case, snapshot, steps)
	return out


def _note_field_approvals(case, snapshot: dict, steps: dict) -> None:
	ruled = {steps.get(r.get("step_id")) for r in snapshot.get("rules", []) if r.get("rule_type") == "Approval"}
	present = {d[0] for d in case.docs}
	for doctype, field in FIELD_APPROVALS.items():
		if doctype in present and doctype not in ruled:
			_note(case, f"approval not checked: {doctype} is approved through its {field} field, and the design has no Workflow rule for it")


def _node(case, doc: tuple) -> str:
	"""A sub-typed document's node (CaseCtx.node_of); else its DocType."""
	return getattr(case, "node_of", {}).get(doc, doc[0])


def _note(case, text: str) -> None:
	if text not in case.notes:
		case.notes.append(text)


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
	"""The frozen state of the signed rule; else (old packs) the current Workflow transition carrying the same condition."""
	if rule.get("approval_state"):
		return rule["approval_state"]
	if not doctype:
		return None
	for workflow in _cached(f"wf:{doctype}", lambda: site_config.workflows_for(doctype)):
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
	detail = f"{rule['rule_field']} {rule['rule_op']} {rule['rule_value']}"
	exc = _exc(case, "Approval", doctype, name, f"-> {state} ({detail})", expected, actual, key=detail)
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


def _upsert_exception(case, exc: dict) -> tuple[str, bool]:
	"""Insert, or refresh the descriptive fields of, the exception with this fingerprint. Returns (fingerprint, inserted)."""
	fp = exception_fingerprint(exc["exception_type"], exc["ref_doctype"], exc["ref_name"], exc["transition"] or exc["expected"], case.cycle)  # as the doctype's validate()
	fields = {k: exc[k] for k in ("transition", "expected", "actual", "user", "lane", "ts")}
	fields.update(case=case.name, cycle=case.cycle, pack=exc.get("pack") or case.pack, company=case.company, stale=0)  # the row follows the latest case that saw it
	name = frappe.db.get_value(EXCEPTION, {"fingerprint": fp})
	if name:
		frappe.db.set_value(EXCEPTION, name, fields, update_modified=False)  # never status/justification/reviewed_*
		return fp, False
	frappe.get_doc(
		{
			"doctype": EXCEPTION,
			"exception_type": exc["exception_type"],
			"ref_doctype": exc["ref_doctype"],
			"ref_name": exc["ref_name"],
			"status": "Unreviewed",
			"fingerprint": fp,
			**fields,
		}
	).insert(ignore_permissions=True)
	return fp, True
