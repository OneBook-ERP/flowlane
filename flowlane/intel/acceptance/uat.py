"""UAT runs (standard §3 section 13; Plan 12 Task 4, R106–R108).

A run lists entry and exit criteria (auto ones evaluated by the server, manual ones ticked by a person), freezes the
signed A and B packs it tests at start, and holds one result per in-scope test. Only a row's tester records its result
(Research Part A §5: the implementation team never marks a script as passed on a tester's behalf). Mined documents are
offered as read-only, advisory evidence. The business owner signs the run: its results are frozen as `results_hash`
(R108: a hash on the run, not an Intel Signed Pack).
"""

import json

import frappe
from frappe.model.naming import getseries
from frappe.utils import get_datetime, getdate, now_datetime, today

from flowlane.intel.acceptance.tests import TEST
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import ids
from flowlane.intel.register.requirement import GAP, PURGE_FLAG
from flowlane.intel.signoff import stages

RUN = "Intel UAT Run"
PACK = "Intel Signed Pack"
ARTEFACT = "Intel Build Artefact"
APPROVER_ROLE = "Intel Approver"
RESULTS = ("Not run", "Pass", "Fail", "Blocked")
RESULT_FIELDS = ("result", "tested_on", "evidence", "attachment", "defect_ref", "defect_severity", "defect_open", "exception_note")
SERVER_FIELDS = ("status", "a_pack", "b_pack", "started_on", "signed_on", "results_hash")
# (kind, auto_key or "", text): auto criteria are evaluated by the server, manual ones ticked by a person (R106)
DEFAULT_CRITERIA = (
	("Entry", "a_signed", "Stage A is signed and still current"),
	("Entry", "b_signed", "Stage B is signed on that stage A"),
	("Entry", "gaps_built", "Every gap element is built and has a build artefact"),
	("Entry", "tests_ready", "Every test in scope is Ready"),
	("Entry", "", "Testers are named for every test"),
	("Entry", "", "Test data is loaded in the UAT environment"),
	("Exit", "all_results", "Every test has a result"),
	("Exit", "no_open_p1_p2", "No open P1 or P2 defect"),
	("Exit", "p3_excepted", "Every open P3 defect has an exception note"),
	("Exit", "", "The business owner accepts the result"),
)
OWNER_ACCEPTS = "The business owner accepts the result"
MINE_FIRST = "Mining has not run since the UAT window opened: mine the UAT site first"


# ---------------------------------------------------------------- pure cores


def exit_findings(results: list[dict]) -> list[str]:
	"""Why the exit criteria fail, from result rows ({test_id, result, defect_ref, defect_severity, defect_open,
	exception_note}); empty = met."""
	out = []
	not_run = [r["test_id"] for r in results if (r.get("result") or "Not run") == "Not run"]
	if not_run:
		out.append(f"Not run: {', '.join(not_run)}")
	blocking = [f"{r['test_id']} ({r.get('defect_ref')} {r.get('defect_severity')})" for r in results if r.get("defect_open") and r.get("defect_severity") in ("P1", "P2")]
	if blocking:
		out.append(f"Open P1 / P2 defects: {', '.join(blocking)}")
	bare = [f"{r['test_id']} ({r.get('defect_ref')})" for r in results if r.get("defect_open") and r.get("defect_severity") == "P3" and not (r.get("exception_note") or "").strip()]
	if bare:
		out.append(f"Open P3 defects without an exception note: {', '.join(bare)}")
	return out


def exit_by_key(results: list[dict]) -> dict:
	findings = exit_findings(results)
	pick = lambda prefix: [f for f in findings if f.startswith(prefix)]  # noqa: E731
	return {"all_results": pick("Not run"), "no_open_p1_p2": pick("Open P1"), "p3_excepted": pick("Open P3")}


def chain_observed(expected: list[str], path: list[str]) -> bool:
	"""`expected` occurs in `path` in order (gaps allowed)."""
	if not expected:
		return False
	it = iter(path)
	return all(any(node == step for node in it) for step in expected)


def path_from_signature(signature: str) -> list[str]:
	"""The case's documents in flow order, from `govern/cases.signature()` text (`(new) > A | A > B [Kind] | …`; a
	sub-typed node reads `DocType · value`, given back as its node id `DocType·value`)."""
	edges, nodes = [], []
	for part in (signature or "").split(" | "):
		left, sep, right = part.partition(" > ")
		if not sep:
			continue
		right = right.rsplit(" [", 1)[0] if right.endswith("]") else right
		a, b = _node(left), _node(right)
		for n in (a, b):
			if n and n not in nodes:
				nodes.append(n)
		if a and b and a != b:
			edges.append((a, b))
	order, placed = [], set()
	incoming = {n: {a for a, b in edges if b == n} for n in nodes}
	while len(order) < len(nodes):
		ready = sorted(n for n in nodes if n not in placed and incoming[n] <= placed) or sorted(n for n in nodes if n not in placed)[:1]
		order.append(ready[0])
		placed.add(ready[0])
	return order


def _node(text: str) -> str | None:
	text = text.strip()
	if not text or text == "(new)":
		return None
	return text.replace(" · ", "·")


def results_hash(results: list[dict]) -> str:
	from flowlane.intel.signoff.snapshot import content_hash

	keys = ("test_id", "result", "defect_ref", "defect_severity", "exception_note")
	rows = sorted(({k: (r.get(k) or None) for k in keys} for r in results), key=lambda r: r["test_id"])
	return content_hash({"results": rows})


# ---------------------------------------------------------------- controller


def name_run(doc) -> None:
	m = frappe.db.get_value("Flowlane Process Map", doc.process_map, ["intel_cycle", "intel_company"], as_dict=True)
	if not m or not m.intel_cycle:
		frappe.throw(frappe._("{0} is not a Process Intel design").format(doc.process_map))
	prefix = f"{ids.client_code(m.intel_company)}-{m.intel_cycle}-UAT"
	doc.run_id = prefix + str(int(getseries(prefix, 1)))
	doc.name = doc.run_id


def validate_run(doc) -> None:
	before = doc.get_doc_before_save()
	server = doc.flags.get("via_uat") or frappe.flags.get(PURGE_FLAG)
	if before is None:
		doc.status = "Planned"
		for f in SERVER_FIELDS[1:]:
			doc.set(f, None)
		doc.set("results", [])
		if not doc.get("criteria"):
			for kind, key, text in DEFAULT_CRITERIA:
				doc.append("criteria", {"kind": kind, "auto_key": key or None, "text": text})
	if doc.business_owner and APPROVER_ROLE not in frappe.get_roles(doc.business_owner):
		frappe.throw(frappe._("The business owner {0} must be an Intel Approver").format(doc.business_owner))
	if doc.window_from and doc.window_to and getdate(doc.window_to) < getdate(doc.window_from):
		frappe.throw(frappe._("The UAT window ends before it starts"))
	if before is None or server:
		return
	if before.status == "Signed":
		frappe.throw(frappe._("UAT run {0} is signed: its results are frozen").format(doc.run_id))
	changed = [f for f in SERVER_FIELDS if str(before.get(f) or "") != str(doc.get(f) or "")]
	if changed:
		frappe.throw(frappe._("{0} of a UAT run is set by the server").format(", ".join(changed)), frappe.PermissionError)
	_guard_criteria(doc, before)
	_guard_results(doc, before)


def _guard_criteria(doc, before) -> None:
	"""Auto criteria are the server's; a manual tick records who checked it."""
	old = {c.name: c for c in before.criteria}
	for c in doc.criteria:
		prev = old.get(c.name)
		if prev and prev.auto_key:
			c.kind, c.auto_key, c.text, c.met, c.evidence, c.checked_by = prev.kind, prev.auto_key, prev.text, prev.met, prev.evidence, prev.checked_by
		elif c.auto_key and not prev:
			frappe.throw(frappe._("Automatic criteria come from the server"))
		elif prev is None or (prev.met or 0) != (c.met or 0) or (prev.evidence or "") != (c.evidence or ""):
			c.checked_by = frappe.session.user if c.met else None
	gone = [c.text for c in before.criteria if c.auto_key and c.name not in {x.name for x in doc.criteria}]
	if gone:
		frappe.throw(frappe._("Automatic criteria cannot be removed: {0}").format(", ".join(gone)))


def _guard_results(doc, before) -> None:
	"""Only the tester writes a result row (System Manager included); rows come from `start` only."""
	old = {r.name: r for r in before.results}
	if {r.name for r in doc.results} != set(old):
		frappe.throw(frappe._("Result rows are created when the run starts and are never added or removed"), frappe.PermissionError)
	for r in doc.results:
		prev = old[r.name]
		if (prev.test, prev.test_id) != (r.test, r.test_id) or (prev.mined_evidence or "") != (r.mined_evidence or ""):
			frappe.throw(frappe._("Row {0}: the test and its mined evidence are set by the server").format(r.idx), frappe.PermissionError)
		if any(str(prev.get(f) or "") != str(r.get(f) or "") for f in RESULT_FIELDS) and r.tester != frappe.session.user:
			frappe.throw(frappe._("Only the tester ({0}) records the result of {1}").format(r.tester or "-", r.test_id), frappe.PermissionError)
		if prev.tester != r.tester:
			if (prev.result or "Not run") != "Not run":
				frappe.throw(frappe._("{0} has a result: its tester cannot change").format(r.test_id))
			if not set(frappe.get_roles()) & {"Intel Consultant", "System Manager"}:
				frappe.throw(frappe._("Only a consultant assigns testers"), frappe.PermissionError)
		_check_row(r)


def _check_row(r) -> None:
	if r.result not in RESULTS:
		frappe.throw(frappe._("Result must be one of {0}").format(", ".join(RESULTS)))
	if r.result in ("Fail", "Blocked") and not ((r.defect_ref or "").strip() and r.defect_severity):
		frappe.throw(frappe._("{0}: a {1} result names its defect and severity").format(r.test_id, r.result.lower()))
	if r.result == "Pass" and frappe.db.get_value(TEST, r.test, "status") != "Ready":
		frappe.throw(frappe._("{0} is not Ready: it cannot pass").format(r.test_id))
	if r.result in ("Fail", "Blocked"):
		r.defect_open = 1
	elif r.result == "Pass":
		r.defect_open = 0


def trash_run(doc) -> None:
	if not frappe.flags.get(PURGE_FLAG):
		frappe.throw(frappe._("A UAT run is never deleted: abandon it instead"))


# ---------------------------------------------------------------- scope and criteria


def latest_b(a_pack: str | None) -> str | None:
	if not a_pack:
		return None
	return frappe.db.get_value(PACK, {"base_pack": a_pack, "stage": "B", "status": "Signed"}, "name", order_by="effective_from desc, creation desc")


def scope_tests(map: str, b_pack: str | None) -> list[dict]:
	"""The tests a run covers: those frozen in the signed B (schema 4); a B signed before tests joined the pack (schema
	3) covers every live test of the design (R107)."""
	snap = json.loads(frappe.db.get_value(PACK, b_pack, "snapshot") or "{}") if b_pack else {}
	rows = frappe.get_all(TEST, filters={"process_map": map, "status": ["!=", "Retired"]}, fields=["name", "test_id", "status"], order_by="test_id asc")
	if "tests" in snap:
		wanted = {t["test_id"] for t in snap["tests"]}
		rows = [r for r in rows if r.test_id in wanted]
	return rows


def evaluate_criteria(run) -> list[dict]:
	"""The auto criteria of `run` (a doc), evaluated now; their rows are updated in memory (the caller saves)."""
	out = []
	keys = {c.auto_key for c in run.criteria if c.auto_key}
	entry = _entry(run) if keys & {"a_signed", "b_signed", "gaps_built", "tests_ready"} else {}
	exits = exit_by_key([r.as_dict() for r in run.results]) if run.results else {"all_results": ["The run has not started"], "no_open_p1_p2": [], "p3_excepted": []}
	for c in run.criteria:
		if not c.auto_key:
			continue
		problems = entry.get(c.auto_key, exits.get(c.auto_key, []))
		c.met = 0 if problems else 1
		c.evidence = "; ".join(problems) if problems else _ok_text(c.auto_key, run)
		out.append({"key": c.auto_key, "met": bool(c.met), "detail": c.evidence})
	return out


def _ok_text(key: str, run) -> str:
	if key == "a_signed":
		return frappe._("Stage A {0}").format(run.get("_a_version") or "signed")
	if key == "b_signed":
		return frappe._("Stage B {0}").format(run.get("_b_version") or "signed")
	return frappe._("Met")


def _entry(run) -> dict:
	a = run.a_pack if run.status != "Planned" else stages.current_a_pack(run.process_map)
	b = run.b_pack if run.status != "Planned" else latest_b(a)
	run._a_version = f"v{frappe.db.get_value(PACK, a, 'version')}" if a else None
	run._b_version = f"v{frappe.db.get_value(PACK, b, 'version')}" if b else None
	out = {"a_signed": [] if a else [frappe._("No current signed stage A")], "b_signed": [] if b else [frappe._("No signed stage B on the current stage A")]}
	elements = frappe.get_all(GAP, filters={"process_map": run.process_map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"]}, fields=["name", "gap_id", "status"], order_by="gap_id asc")
	built = set(frappe.get_all(ARTEFACT, filters={"gap": ["in", [e.name for e in elements] or [""]]}, pluck="gap"))
	out["gaps_built"] = [f"{e.gap_id} is {e.status}" for e in elements if e.status not in ("Built", "Verified")] + [f"{e.gap_id} has no build artefact" for e in elements if e.name not in built]
	tests = scope_tests(run.process_map, b)
	out["tests_ready"] = [f"{t.test_id} is {t.status}" for t in tests if t.status != "Ready"] or ([] if tests else [frappe._("No tests in scope")])
	return out


# ---------------------------------------------------------------- actions


def _save(run) -> None:
	run.flags.via_uat = True
	with intel_write():
		run.save(ignore_permissions=True)


def start(run_name: str, testers: dict | None = None) -> dict:
	"""Entry criteria met (auto and manual) → In Progress: the current A and its signed B are frozen and each Ready
	in-scope test gets a Not run row with its tester (`testers`: {test_id: user}, "*" for the rest)."""
	run = frappe.get_doc(RUN, run_name)
	if run.status != "Planned":
		frappe.throw(frappe._("{0} is {1}: only a planned run starts").format(run.run_id, run.status))
	evaluate_criteria(run)
	unmet = [c.text + (f" ({c.evidence})" if c.auto_key and c.evidence else "") for c in run.criteria if c.kind == "Entry" and not c.met]
	if unmet:
		frappe.throw("<br>".join([frappe._("Entry criteria not met:"), *unmet]), title=frappe._("UAT cannot start"))
	testers = testers or {}
	a = stages.current_a_pack(run.process_map)
	b = latest_b(a)
	tests = [t for t in scope_tests(run.process_map, b) if t.status == "Ready"]
	missing = [t.test_id for t in tests if not (testers.get(t.test_id) or testers.get("*"))]
	if missing:
		frappe.throw(frappe._("Name a tester for {0}").format(", ".join(missing)))
	run.a_pack, run.b_pack, run.started_on, run.status = a, b, now_datetime(), "In Progress"
	for t in tests:
		run.append("results", {"test": t.name, "test_id": t.test_id, "tester": testers.get(t.test_id) or testers.get("*"), "result": "Not run"})
	_save(run)
	return run.as_dict()


def record(run_name: str, test_id: str, result: str, evidence: str = "", defect_ref: str = "", defect_severity: str = "", exception_note: str = "", tested_on=None) -> dict:
	run = frappe.get_doc(RUN, run_name)
	if run.status not in ("In Progress", "Completed"):
		frappe.throw(frappe._("{0} is {1}: results are recorded while it is in progress").format(run.run_id, run.status))
	row = next((r for r in run.results if r.test_id == test_id), None)
	if not row:
		frappe.throw(frappe._("{0} is not in {1}").format(test_id, run.run_id))
	if row.tester != frappe.session.user:
		frappe.throw(frappe._("Only the tester ({0}) records the result of {1}").format(row.tester, test_id), frappe.PermissionError)
	row.update(
		{
			"result": result,
			"evidence": evidence or row.evidence,
			"defect_ref": defect_ref or row.defect_ref,
			"defect_severity": defect_severity or row.defect_severity,
			"exception_note": exception_note or row.exception_note,
			"tested_on": tested_on or today(),
		}
	)
	_check_row(row)
	run.status = "Completed" if all(r.result != "Not run" for r in run.results) else "In Progress"
	_save(run)
	return row.as_dict()


def uat_evidence(run_name: str, test_id: str) -> tuple[list[dict], str | None]:
	"""Mined cases that show the test's expected chain, created by its tester inside the run window: read only and
	advisory (R109) — the suggestion is kept on the row, the result is never changed."""
	run = frappe.get_doc(RUN, run_name)
	row = next((r for r in run.results if r.test_id == test_id), None)
	if not row:
		frappe.throw(frappe._("{0} is not in {1}").format(test_id, run.run_id))
	if not (run.window_from and run.window_to):
		return [], frappe._("Set the UAT window first")
	last = frappe.db.get_single_value("Intel Settings", "last_mined_at")
	if not last or get_datetime(last) < get_datetime(run.window_from):
		return [], MINE_FIRST
	expected = json.loads(frappe.db.get_value(TEST, row.test, "expected_chain") or "[]")
	if not expected:
		return [], frappe._("{0} has no expected chain").format(test_id)
	m = frappe.db.get_value("Flowlane Process Map", run.process_map, ["intel_cycle", "intel_company"], as_dict=True)
	cases = frappe.get_all(
		"Intel Case",
		filters={"cycle": m.intel_cycle, "company": m.intel_company, "first_ts": ["between", [f"{run.window_from} 00:00:00", f"{run.window_to} 23:59:59"]]},
		fields=["name", "anchor_doctype", "anchor_name", "path_signature", "first_ts"],
		order_by="first_ts asc, name asc",
	)
	owners = _owners(cases)
	out = []
	for c in cases:
		path = path_from_signature(c.path_signature)
		if owners.get((c.anchor_doctype, c.anchor_name)) == row.tester and chain_observed(expected, path):
			out.append({"case": c.name, "anchor": {"doctype": c.anchor_doctype, "name": c.anchor_name}, "path": path, "first_ts": str(c.first_ts)})
	if run.status != "Signed":
		row.mined_evidence = json.dumps([{"case": e["case"], "anchor": e["anchor"]["name"]} for e in out])
		_save(run)
	return out, None


def _owners(cases: list) -> dict:
	by_dt: dict = {}
	for c in cases:
		by_dt.setdefault(c.anchor_doctype, []).append(c.anchor_name)
	out = {}
	for dt, names in by_dt.items():
		if frappe.db.exists("DocType", dt):
			for r in frappe.get_all(dt, filters={"name": ["in", names]}, fields=["name", "owner"]):
				out[(dt, r.name)] = r.owner
	return out


def sign(run_name: str) -> dict:
	run = frappe.get_doc(RUN, run_name)
	if frappe.session.user != run.business_owner:
		frappe.throw(frappe._("Only the business owner ({0}) signs this UAT run").format(run.business_owner or "-"), frappe.PermissionError)
	if run.status not in ("In Progress", "Completed"):
		frappe.throw(frappe._("{0} is {1}: it cannot be signed").format(run.run_id, run.status))
	evaluate_criteria(run)
	for c in run.criteria:
		if c.kind == "Exit" and not c.auto_key and c.text == OWNER_ACCEPTS:
			c.met, c.checked_by = 1, frappe.session.user  # signing is the owner's acceptance
	unmet = [c.text + (f" ({c.evidence})" if c.auto_key and c.evidence else "") for c in run.criteria if c.kind == "Exit" and not c.met]
	if unmet:
		frappe.throw("<br>".join([frappe._("Exit criteria not met:"), *unmet]), title=frappe._("UAT cannot be signed"))
	run.results_hash = results_hash([r.as_dict() for r in run.results])
	run.status, run.signed_on = "Signed", now_datetime()
	_save(run)
	return run.as_dict()


def abandon(run_name: str) -> dict:
	run = frappe.get_doc(RUN, run_name)
	if run.status == "Signed":
		frappe.throw(frappe._("A signed run cannot be abandoned"))
	run.status = "Abandoned"
	_save(run)
	return run.as_dict()
