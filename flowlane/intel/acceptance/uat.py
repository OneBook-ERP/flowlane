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
RESULT_FIELDS = ("result", "tested_on", "evidence", "attachment", "defect_ref", "defect_severity", "defect_open")  # the tester's
OWNER_FIELDS = ("exception_note", "exception_by")  # the business owner's (R117)
SERVER_FIELDS = ("status", "a_pack", "b_pack", "started_on", "signed_on", "results_hash", "hash_version", "reopen_log")
START_FROZEN = ("process_map", "business_owner", "window_from", "window_to")  # fixed once the run starts (R119)
BUILDER_ROLES = ("Intel Consultant", "Intel Senior Consultant")  # the implementation side: never the business owner
NOTHING_TO_BUILD = ("S0", "S1", "P1")  # as completeness (R113): standard as is, a setting, a process change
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
	("Exit", "p3_excepted", "Every open P3 / P4 defect and Blocked test has an exception accepted by the business owner"),
	("Exit", "", "The business owner accepts the result"),
)
OWNER_ACCEPTS = "The business owner accepts the result"
AUTO_KEYS = {key for _, key, _ in DEFAULT_CRITERIA if key}
MINE_FIRST = "Mining has not run since the UAT window opened: mine the UAT site first"


# ---------------------------------------------------------------- pure cores


def exit_findings(results: list[dict]) -> list[str]:
	"""Why the exit criteria fail, from result rows ({test_id, result, defect_ref, defect_severity, defect_open,
	exception_note, exception_by}); empty = met. R117: an open P1 / P2 failure always blocks; an open P3 / P4 failure
	and a Blocked test (not executed, any severity) block unless the business owner accepted an exception."""
	out = []
	not_run = [r["test_id"] for r in results if (r.get("result") or "Not run") == "Not run"]
	if not_run:
		out.append(f"Not run: {', '.join(not_run)}")
	failing = [r for r in results if r.get("result") == "Fail" and r.get("defect_open")]
	blocking = [f"{r['test_id']} ({r.get('defect_ref')} {r.get('defect_severity')})" for r in failing if r.get("defect_severity") in ("P1", "P2")]
	if blocking:
		out.append(f"Open P1 / P2 defects: {', '.join(blocking)}")
	excepted = lambda r: bool((r.get("exception_note") or "").strip() and r.get("exception_by"))  # noqa: E731
	bare = [f"{r['test_id']} ({r.get('defect_ref')} {r.get('defect_severity')})" for r in failing if r.get("defect_severity") in ("P3", "P4") and not excepted(r)]
	bare += [f"{r['test_id']} (Blocked: {r.get('defect_ref')})" for r in results if r.get("result") == "Blocked" and not excepted(r)]
	if bare:
		out.append(f"Open P3 / P4 defects or Blocked tests without an exception accepted by the business owner: {', '.join(bare)}")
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


HASH_ROW_KEYS = ("test_id", "tester", "tested_on", "result", "defect_ref", "defect_severity", "defect_open", "exception_note", "exception_by")
HASH_V2_ROW_KEYS = ("evidence",)
CRITERION_KEYS = ("kind", "text", "met", "checked_by")
HASH_VERSION = 2  # v1: rows without evidence; v2 adds the evidence text and the manual criteria (R125)


def _norm(v):
	return str(v) if v not in (None, "", 0) else None  # dates and checks as text


def results_hash(run_id: str, a_hash: str | None, b_hash: str | None, results: list[dict], criteria: list[dict] | None = None, version: int = 1) -> str:
	"""What the business owner signs (R120): the run, the A and B packs it tested and every row (tester, date, result,
	defect, severity, exception); from v2 also each row's evidence text and the manual criteria (R125)."""
	from flowlane.intel.signoff.snapshot import content_hash

	keys = HASH_ROW_KEYS + (HASH_V2_ROW_KEYS if version >= 2 else ())
	rows = sorted(({k: _norm(r.get(k)) for k in keys} for r in results), key=lambda r: r["test_id"])
	body = {"run_id": run_id, "a_hash": a_hash, "b_hash": b_hash, "results": rows}
	if version >= 2:
		manual = [{k: _norm(c.get(k)) for k in CRITERION_KEYS} for c in (criteria or []) if not c.get("auto_key")]
		body["hash_version"] = version
		body["criteria"] = sorted(manual, key=lambda c: (c["kind"] or "", c["text"] or ""))
	return content_hash(body)


def run_hash(doc, version: int | None = None) -> str:
	"""The run's hash under `version` (default: the version it was signed with; an unversioned signature is v1)."""
	pack_hash = lambda name: frappe.db.get_value(PACK, name, "content_hash") if name else None  # noqa: E731
	version = version or doc.get("hash_version") or 1
	return results_hash(
		doc.run_id, pack_hash(doc.a_pack), pack_hash(doc.b_pack), [r.as_dict() for r in doc.results], [c.as_dict() for c in doc.criteria], version
	)


def intact(doc) -> bool | None:
	"""For a signed run: do its rows (as stored now) still hash to the signature? None when not signed."""
	if doc.status != "Signed":
		return None
	return run_hash(doc) == doc.results_hash


def verify_signed_runs(map: str | None = None) -> list[str]:
	"""Signed runs whose stored rows no longer match their signature (R120); empty = all intact."""
	filters = {"status": "Signed", **({"process_map": map} if map else {})}
	return [n for n in frappe.get_all(RUN, filters=filters, pluck="name", order_by="name asc") if not intact(frappe.get_doc(RUN, n))]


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
		for c in doc.criteria:
			if c.auto_key and c.auto_key not in AUTO_KEYS:
				frappe.throw(frappe._("Unknown automatic criterion {0}").format(c.auto_key))
			c.checked_by = None if c.auto_key or not c.met else frappe.session.user
	_check_owner(doc)
	if doc.window_from and doc.window_to and getdate(doc.window_to) < getdate(doc.window_from):
		frappe.throw(frappe._("The UAT window ends before it starts"))
	if before is None or frappe.flags.get(PURGE_FLAG):
		return
	if before.status == "Signed" and not doc.flags.get("via_reopen"):
		frappe.throw(frappe._("UAT run {0} is signed: its results are frozen (reopen it to change them)").format(doc.run_id))
	if str(before.process_map or "") != str(doc.process_map or ""):
		frappe.throw(frappe._("A UAT run stays on its design"), frappe.PermissionError)
	if before.status != "Planned":
		moved = [f for f in START_FROZEN if str(before.get(f) or "") != str(doc.get(f) or "")]
		if moved:
			frappe.throw(frappe._("{0} of a UAT run cannot change once it has started").format(", ".join(moved)), frappe.PermissionError)
	if server:
		return
	changed = [f for f in SERVER_FIELDS if str(before.get(f) or "") != str(doc.get(f) or "")]
	if changed:
		frappe.throw(frappe._("{0} of a UAT run is set by the server").format(", ".join(changed)), frappe.PermissionError)
	_guard_criteria(doc, before)
	_guard_results(doc, before)


def _check_owner(doc) -> None:
	"""The business owner is a client-side Intel Approver, never someone on the implementation side (R119)."""
	if not doc.business_owner:
		return
	roles = set(frappe.get_roles(doc.business_owner))
	if APPROVER_ROLE not in roles:
		frappe.throw(frappe._("The business owner {0} must be an Intel Approver").format(doc.business_owner))
	if doc.business_owner == "Administrator":
		frappe.throw(frappe._("Administrator cannot be the business owner: choose a client approver"))
	if roles & set(BUILDER_ROLES):
		frappe.throw(frappe._("The business owner {0} is on the implementation team (Intel Consultant): choose a client approver").format(doc.business_owner))
	if any(r.tester == doc.business_owner for r in doc.results):
		frappe.throw(frappe._("The business owner cannot also be a tester"))


def check_tester(user: str | None, owner: str | None) -> None:
	if not user:
		frappe.throw(frappe._("Name a tester"))
	if user == owner:
		frappe.throw(frappe._("The business owner {0} cannot also be a tester").format(user))
	if not frappe.db.get_value("User", {"name": user, "enabled": 1, "user_type": "System User"}):
		frappe.throw(frappe._("Tester {0} is not an enabled system user").format(user))


def _guard_criteria(doc, before) -> None:
	"""Auto criteria are the server's; a manual tick records who checked it — the server sets `checked_by`."""
	old = {c.name: c for c in before.criteria}
	for c in doc.criteria:
		prev = old.get(c.name)
		if prev and prev.auto_key:
			c.kind, c.auto_key, c.text, c.met, c.evidence, c.checked_by = prev.kind, prev.auto_key, prev.text, prev.met, prev.evidence, prev.checked_by
			continue
		if c.auto_key:
			frappe.throw(frappe._("Automatic criteria come from the server"))
		if prev is None or (prev.met or 0) != (c.met or 0) or (prev.evidence or "") != (c.evidence or ""):
			c.checked_by = frappe.session.user if c.met else None
		else:
			c.checked_by = prev.checked_by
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
		if any(str(prev.get(f) or "") != str(r.get(f) or "") for f in OWNER_FIELDS) and frappe.session.user != doc.business_owner:
			frappe.throw(frappe._("Only the business owner accepts an exception ({0})").format(r.test_id), frappe.PermissionError)
		if prev.tester != r.tester:
			if (prev.result or "Not run") != "Not run":
				frappe.throw(frappe._("{0} has a result: its tester cannot change").format(r.test_id))
			if not set(frappe.get_roles()) & {"Intel Consultant", "System Manager"}:
				frappe.throw(frappe._("Only a consultant assigns testers"), frappe.PermissionError)
			check_tester(r.tester, doc.business_owner)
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


def current_b(a_pack: str | None, map: str) -> tuple[str | None, str | None]:
	"""(the latest Signed B on `a_pack` when the design still rebuilds to it, why not) — R118: UAT tests what the
	client signed, so a register or test change after B needs a new B first."""
	from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, rebuild_args

	b = latest_b(a_pack)
	if not b:
		return None, frappe._("No signed stage B on the current stage A")
	stored, signed_hash = frappe.db.get_value(PACK, b, ["snapshot", "content_hash"])
	if content_hash(build_snapshot(map, **rebuild_args(json.loads(stored)))) != signed_hash:
		return None, frappe._("Stage B changed since it was signed (requirements or tests): re-sign B first")
	return b, None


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
		problems = entry.get(c.auto_key, exits.get(c.auto_key)) if c.auto_key in AUTO_KEYS else None
		if problems is None:
			problems = [frappe._("Unknown automatic criterion {0}").format(c.auto_key)]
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
	b, why = (run.b_pack, None) if run.status != "Planned" else current_b(a, run.process_map)
	run._a_version = f"v{frappe.db.get_value(PACK, a, 'version')}" if a else None
	run._b_version = f"v{frappe.db.get_value(PACK, b, 'version')}" if b else None
	out = {"a_signed": [] if a else [frappe._("No current signed stage A")], "b_signed": [] if b else [why or frappe._("No signed stage B on the current stage A")]}
	elements = frappe.get_all(
		GAP,
		filters={"process_map": run.process_map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"]},
		fields=["name", "gap_id", "status", "fix_type"],
		order_by="gap_id asc",
	)
	elements = [e for e in elements if e.fix_type not in NOTHING_TO_BUILD]  # nothing to build (R113)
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
	"""Entry criteria met (auto and manual) → In Progress: the current A and its current signed B are frozen and each
	Ready in-scope test gets a Not run row with its tester (`testers`: {test_id: user}, "*" for the rest; never the
	business owner)."""
	run = frappe.get_doc(RUN, run_name)
	if run.status != "Planned":
		frappe.throw(frappe._("{0} is {1}: only a planned run starts").format(run.run_id, run.status))
	if not run.business_owner:
		frappe.throw(frappe._("Name the business owner before the run starts"))
	evaluate_criteria(run)
	unmet = [c.text + (f" ({c.evidence})" if c.auto_key and c.evidence else "") for c in run.criteria if c.kind == "Entry" and not c.met]
	if unmet:
		frappe.throw("<br>".join([frappe._("Entry criteria not met:"), *unmet]), title=frappe._("UAT cannot start"))
	testers = testers or {}
	a = stages.current_a_pack(run.process_map)
	b, _ = current_b(a, run.process_map)
	tests = [t for t in scope_tests(run.process_map, b) if t.status == "Ready"]
	missing = [t.test_id for t in tests if not (testers.get(t.test_id) or testers.get("*"))]
	if missing:
		frappe.throw(frappe._("Name a tester for {0}").format(", ".join(missing)))
	for user in {testers.get(t.test_id) or testers.get("*") for t in tests}:
		check_tester(user, run.business_owner)
	run.a_pack, run.b_pack, run.started_on, run.status = a, b, now_datetime(), "In Progress"
	for t in tests:
		run.append("results", {"test": t.name, "test_id": t.test_id, "tester": testers.get(t.test_id) or testers.get("*"), "result": "Not run"})
	_save(run)
	return run.as_dict()


KEEP = object()


def record(run_name: str, test_id: str, result: str, evidence=KEEP, defect_ref=KEEP, defect_severity=KEEP, tested_on=None) -> dict:
	"""The tester's result. A field passed as "" is cleared; one not passed is kept. A new result or severity drops an
	exception the owner accepted on the earlier one (R117); so does a new defect reference (R125)."""
	run = frappe.get_doc(RUN, run_name)
	if run.status not in ("In Progress", "Completed"):
		frappe.throw(frappe._("{0} is {1}: results are recorded while it is in progress").format(run.run_id, run.status))
	row = next((r for r in run.results if r.test_id == test_id), None)
	if not row:
		frappe.throw(frappe._("{0} is not in {1}").format(test_id, run.run_id))
	if row.tester != frappe.session.user:
		frappe.throw(frappe._("Only the tester ({0}) records the result of {1}").format(row.tester, test_id), frappe.PermissionError)
	before = (row.result, row.defect_ref, row.defect_severity)
	for field, value in (("evidence", evidence), ("defect_ref", defect_ref), ("defect_severity", defect_severity)):
		if value is not KEEP and value is not None:
			row.set(field, (value or "").strip() or None)
	row.result, row.tested_on = result, tested_on or today()
	if result == "Pass":
		row.defect_severity = row.defect_severity if row.defect_ref else None
	if (row.result, row.defect_ref, row.defect_severity) != before:
		row.exception_note, row.exception_by = None, None
	_check_row(row)
	run.status = "Completed" if all(r.result != "Not run" for r in run.results) else "In Progress"
	_save(run)
	return row.as_dict()


def accept_exception(run_name: str, test_id: str, note: str) -> dict:
	"""The business owner accepts an open P3 / P4 failure or a Blocked test with a reason (empty note withdraws it).
	An open P1 / P2 failure is never accepted (R117)."""
	run = frappe.get_doc(RUN, run_name)
	if frappe.session.user != run.business_owner:
		frappe.throw(frappe._("Only the business owner ({0}) accepts an exception").format(run.business_owner or "-"), frappe.PermissionError)
	if run.status not in ("In Progress", "Completed"):
		frappe.throw(frappe._("{0} is {1}: exceptions are accepted while it is open").format(run.run_id, run.status))
	row = next((r for r in run.results if r.test_id == test_id), None)
	if not row:
		frappe.throw(frappe._("{0} is not in {1}").format(test_id, run.run_id))
	note = (note or "").strip()
	if note and not (row.result == "Blocked" or (row.result == "Fail" and row.defect_open and row.defect_severity in ("P3", "P4"))):
		frappe.throw(frappe._("{0}: only an open P3 / P4 failure or a Blocked test takes an exception").format(test_id))
	row.exception_note, row.exception_by = (note, frappe.session.user) if note else (None, None)
	_save(run)
	return row.as_dict()


def uat_evidence(run_name: str, test_id: str) -> tuple[list[dict], str | None]:
	"""Mined cases that show the test's expected chain, created by its tester inside the run window: read only and
	advisory (R109) — the suggestion is kept on an open run's row, the result is never changed."""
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
	if run.status in ("In Progress", "Completed"):
		row.mined_evidence = json.dumps([{"case": e["case"], "anchor": e["anchor"]["name"]} for e in out])
		_save(run)
	return out, None if out else frappe._("No case in the run window shows {0}, created by {1}").format(" → ".join(expected), row.tester)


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


def sign_blockers(run) -> list[str]:
	"""Beyond the exit criteria (R118): the run must still test the current A and B, and every Ready test in scope
	must have a row."""
	out = []
	a = stages.current_a_pack(run.process_map)
	if run.a_pack != a:
		out.append(frappe._("Stage A changed since the run started: re-sign A and B, then run UAT again"))
		return out
	b, why = current_b(a, run.process_map)
	if run.b_pack != b:
		out.append(why or frappe._("A newer stage B was signed after the run started: run UAT on it"))
		return out
	have = {r.test_id for r in run.results}
	extra = [t.test_id for t in scope_tests(run.process_map, b) if t.status == "Ready" and t.test_id not in have]
	if extra:
		out.append(frappe._("Ready tests not in this run: {0}").format(", ".join(extra)))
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
	unmet += sign_blockers(run)
	if unmet:
		frappe.throw("<br>".join([frappe._("Exit criteria not met:"), *unmet]), title=frappe._("UAT cannot be signed"))
	run.hash_version = HASH_VERSION
	run.results_hash = run_hash(run, HASH_VERSION)
	run.status, run.signed_on = "Signed", now_datetime()
	_save(run)
	return run.as_dict()


def reopen(run_name: str, reason: str) -> dict:
	"""Clear the signature of a signed run so results can change again (the business owner or a consultant); the full
	cleared hash, who and why are appended to the run's server-only `reopen_log` (R125) and the owner signs again."""
	run = frappe.get_doc(RUN, run_name)
	if run.status != "Signed":
		frappe.throw(frappe._("{0} is not signed").format(run.run_id))
	if frappe.session.user != run.business_owner and not set(frappe.get_roles()) & {"Intel Consultant", "System Manager"}:
		frappe.throw(frappe._("Only the business owner or a consultant reopens a signed run"), frappe.PermissionError)
	if not (reason or "").strip():
		frappe.throw(frappe._("Say why the run is reopened"))
	was, signed_on, version = run.results_hash, run.signed_on, run.hash_version or 1
	run.status = "Completed" if all(r.result != "Not run" for r in run.results) else "In Progress"
	run.signed_on, run.results_hash, run.hash_version = None, None, None
	entry = f"{now_datetime()} reopened by {frappe.session.user}: {reason.strip()} | cleared signature v{version} {was} of {signed_on}"
	run.reopen_log = "\n".join(x for x in (run.reopen_log, entry) if x)
	for c in run.criteria:
		if c.kind == "Exit" and not c.auto_key and c.text == OWNER_ACCEPTS:
			c.met, c.checked_by = 0, None
	run.flags.via_reopen = True
	_save(run)
	run.add_comment("Info", frappe._("Reopened by {0}: {1} (signature {2} cleared)").format(frappe.session.user, reason.strip(), (was or "")[:12]))
	return run.as_dict()


def abandon(run_name: str) -> dict:
	run = frappe.get_doc(RUN, run_name)
	if run.status == "Signed":
		frappe.throw(frappe._("A signed run cannot be abandoned"))
	run.status = "Abandoned"
	_save(run)
	return run.as_dict()
