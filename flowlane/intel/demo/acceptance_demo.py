"""Acceptance, UAT and audit demo (Plan 12) on Demo Trading Co P2P and O2C.

    bench --site intel.localhost execute flowlane.intel.demo.acceptance_demo.setup
    bench --site intel.localhost execute flowlane.intel.demo.acceptance_demo.teardown

What it builds (idempotent: tests are matched by title, runs by title, artefacts by their record). Every record setup
creates is listed in a manifest (the `intel_acceptance_demo` default); teardown deletes exactly those and nothing else
(R122): never a migrated (legacy) test, never a test any B pack holds, never a record someone else made.
- the standard tests of the library for each design's paths, made Ready;
- Gherkin tests for every Must requirement and every live gap element, with negative tests for the capex check;
- build artefacts: G-ID tags in the descriptions / scripts of the Trading P2P customisations (found by a scan) and
  manual links for what has no free text; the Assignment Rule "Capex PO review" and the PO override hook are left
  undocumented on purpose; gap elements with an artefact are marked Built;
- stage A re-signed only if the tags changed it, then stage B at schema 4 (with the tests). Setup refuses before it
  changes anything when a demo design changed since the demo last signed it, or its latest signed pack is not the
  demo's: it never signs someone else's edits (R125); `setup(force_resign=True)` signs them anyway;
- DTC-P2P-UAT1: signed by the business owner, mostly Pass, DEF-101 (P2) failed then fixed and passed, a P3 accepted
  with an exception note, mined evidence on one test; the O2C run left In Progress with two tests not run.
Server Scripts stay disabled: their text is edited, never run.
"""

import json

import frappe

from flowlane.intel.acceptance import artefacts, library, uat
from flowlane.intel.api import register as api
from flowlane.intel.demo.masters import user_email
from flowlane.intel.demo.register_demo import TRADING, _current_b, _map, _sign
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import ids
from flowlane.intel.register.requirement import GAP, PURGE_FLAG, REQUIREMENT
from flowlane.intel.signoff.diff import diff_snapshots
from flowlane.intel.signoff.snapshot import SNAPSHOT_SCHEMA, build_snapshot, content_hash, rebuild_args

TEST = "Intel Acceptance Test"
RUN = "Intel UAT Run"
TESTER, OWNER = "Ravi", "Priya"  # Ravi raised the demo POs (mined evidence is filtered by the anchor's owner)
P2P_RUN, O2C_RUN = "Capex buying — round 1", "Order to cash — round 1"
PACK = "Intel Signed Pack"
MANIFEST = "intel_acceptance_demo"  # {"tests", "artefacts", "runs", "packs": [names]} — what setup created and signed
KINDS = ("tests", "artefacts", "runs", "packs")
DEMO_DESIGNATION = "Demo approver"  # what register_demo and this demo sign as
WINDOW = ("2026-11-02", "2026-11-30")  # the demo event log ends on 10 Nov: the window starts early enough to hold cases


def s(title, *steps):
	return "\n".join([f"Scenario: {title}", *steps])


# key: REQ suffix (requirement test) or REQ-G suffix (gap test); (kind, title, scenario, test data, expected chain)
P2P = [
	("R003", "Requirement", "PO from an approved material request", s("PO from an approved material request", "Given an approved material request for 10 Nos of Office Chair", "When the buyer makes a purchase order from it", "Then the purchase order lists the material request on each line"), "Item Office Chair, 10 Nos", ["Material Request", "Purchase Order"]),
	("R004", "Requirement", "Invoice matched to PO and receipt", s("Invoice matched to PO and receipt", "Given a purchase order received in full", "When the accountant makes the purchase invoice from the receipt", "Then the invoice quantities and rates match the receipt"), "Supplier Rao Traders, PO for 25,000", ["Purchase Order", "Purchase Receipt", "Purchase Invoice"]),
	("R001-G1", "Gap", "GRN print format", s("GRN print format", "Given a submitted purchase receipt", "When the store keeper prints it", "Then the print shows the PO number and the received quantities"), None, []),
	("R002-G1", "Gap", "Supplier rating report", s("Supplier rating report", "Given receipts from three suppliers this quarter", "When the purchase manager opens the supplier rating report", "Then each supplier shows its on-time delivery rate"), None, []),
	("R005-G1", "Gap", "Capex flag on the PO", s("Capex flag on the PO", "Given a new purchase order", "When the buyer ticks Capital expenditure", "Then the PO is saved as a capex PO"), "Laptop purchase for 1,20,000", []),
	("R006-G1", "Gap", "Budget code on capex POs", s("Budget code on capex POs", "Given a capex purchase order", "When the buyer saves it with budget code CAPEX-IT-26", "Then the budget code is kept on the PO"), "Budget code CAPEX-IT-26", []),
	("R006-G1", "Negative", "Capex PO without a budget code is refused", s("Capex PO without a budget code is refused", "Given a capex purchase order without a budget code", "When the buyer saves it", "Then the PO is not saved", "And the buyer is asked for a budget code"), None, []),
	("R007-G1", "Gap", "Required By on capex POs", s("Required By on capex POs", "Given a capex purchase order", "When the buyer leaves Required By empty", "Then the PO asks for a Required By date"), None, []),
	("R008-G1", "Gap", "PO approval", s("PO approval", "Given a purchase order saved by a buyer", "When the purchase manager approves it", "Then the PO can be submitted to the supplier"), None, ["Purchase Order"]),
	("R009-G1", "Gap", "Capex block on the PO print", s("Capex block on the PO print", "Given a submitted capex purchase order", "When the buyer prints it", "Then the print shows the budget code"), None, []),
	("R010-G1", "Gap", "Capex spend report", s("Capex spend report", "Given capex POs on two budget codes this month", "When the CFO opens the capex spend report", "Then spend is shown per budget code"), None, []),
	("R011-G1", "Gap", "Capex PO within budget goes through", s("Capex PO within budget goes through", "Given budget code CAPEX-IT-26 with 2,00,000 left", "When the buyer submits a capex PO for 1,20,000", "Then the PO is submitted"), "Budget CAPEX-IT-26: 2,00,000 left", ["Purchase Order", "Purchase Receipt"]),
	("R011-G1", "Negative", "Capex PO above budget is blocked", s("Capex PO above budget is blocked", "Given budget code CAPEX-IT-26 with 2,00,000 left", "When the buyer submits a capex PO for 6,00,000", "Then the PO is not submitted", "And the buyer sees the remaining budget"), "PO for 6,00,000 against 2,00,000 left", []),
	("R011-G2", "Gap", "Budget owner told of a blocked capex PO", s("Budget owner told of a blocked capex PO", "Given a capex PO blocked by the budget check", "When the block happens", "Then the budget owner gets an email naming the PO"), None, []),
	("R012-G1", "Gap", "PO pushed to the supplier portal", s("PO pushed to the supplier portal", "Given a top-20 supplier on the portal", "When the buyer submits a PO to that supplier", "Then the PO appears on the supplier portal within 5 minutes"), "Supplier Rao Traders (portal)", []),
]
O2C = [
	("R001-G1", "Gap", "Order above the credit limit needs approval", s("Order above the credit limit needs approval", "Given a customer with 1,00,000 credit left", "When the salesperson submits an order for 1,50,000", "Then the order waits for the sales manager"), "Customer Mehta Stores, limit 5,00,000", []),
	("R002-G1", "Gap", "E-invoice from the sales invoice", s("E-invoice from the sales invoice", "Given a submitted sales invoice to a registered customer", "When the accountant generates the e-invoice", "Then the invoice carries an IRN"), None, []),
	("R003-G1", "Gap", "Delivery note print", s("Delivery note print", "Given a submitted delivery note", "When the store keeper prints it", "Then the print shows the driver and vehicle number"), None, []),
	("R004-G1", "Gap", "Material request from a sales order", s("Material request from a sales order", "Given a sales order with a made-to-order line", "When the salesperson submits it", "Then a material request for that line exists"), None, ["Sales Order", "Material Request"]),
	("R006", "Requirement", "Sales order from a quotation", s("Sales order from a quotation", "Given a submitted quotation", "When the salesperson makes a sales order from it", "Then the prices carry over"), None, ["Quotation", "Sales Order"]),
	("R008", "Requirement", "Invoice from the delivery note", s("Invoice from the delivery note", "Given a submitted delivery note", "When the accountant makes the sales invoice from it", "Then only the shipped quantities are billed"), None, ["Sales Order", "Delivery Note", "Sales Invoice"]),
]
# Trading P2P customisations tagged with their gap element: (doctype, name, field, G-ID suffix)
TAGS = [
	("Custom Field", "Purchase Order-custom_capex", "description", "R005-G1"),
	("Custom Field", "Purchase Order-custom_budget_code", "description", "R006-G1"),
	("Server Script", "Purchase Order - Capex budget check", "script", "R011-G1"),
	("Client Script", "Purchase Order - Capex", "script", "R006-G1"),
]
# records without free text (or whose name is signed): (G-ID suffix, artefact type, ref doctype, ref name, note)
P2P_LINKS = [
	("R007-G1", "Property Setter", "Property Setter", "Purchase Order-schedule_date-mandatory_depends_on", ""),
	("R008-G1", "Workflow", "Workflow", "PO Approval", ""),
	("R008-G1", "Custom Field", "Custom Field", "Purchase Order-workflow_state", ""),
	("R009-G1", "Print Format", "Print Format", "Purchase Order - Capex", ""),
	("R011-G2", "Notification", "Notification", "Capex PO submitted", ""),
	("R001-G1", "Other", "Other", "GRN print format", "Print format from the earlier project (legacy gap)"),
	("R002-G1", "Other", "Other", "Supplier rating report", "Report builder report from the earlier project (legacy gap)"),
	("R010-G1", "Other", "Other", "Capex spend report", "Report builder report, saved under Purchase reports"),
	("R012-G1", "Commit", None, None, "Supplier portal connector, branch feature/portal-sync"),
]
O2C_LINKS = [
	("R004-G1", artefacts.CODE, artefacts.CODE, "intel_custom_demo/intel_custom_demo/events.py", "doc_events Sales Order on_submit"),
	("R001-G1", "Other", "Other", "Credit-limit approval workflow", "Workflow on Sales Order"),
	("R002-G1", "Other", "Other", "india_compliance e-invoice", "Marketplace app, configured"),
	("R003-G1", "Other", "Other", "Delivery note print format", "Print format"),
]


def manifest() -> dict:
	stored = frappe.db.get_value("DefaultValue", {"parent": "__default", "defkey": MANIFEST}, "defvalue")  # uncached
	data = json.loads(stored or "{}")
	return {k: list(data.get(k, [])) for k in KINDS}


def _remember(kind: str, name: str) -> None:
	data = manifest()
	if name not in data[kind]:
		data[kind].append(name)
		frappe.db.set_default(MANIFEST, json.dumps(data))


def setup(commit: bool = True, force_resign: bool = False) -> dict:
	frappe.set_user("Administrator")
	tester, owner = _users()
	p2p, o2c = _map("P2P", TRADING), _map("O2C", TRADING)
	if not force_resign:
		_refuse_changed_designs([p2p, o2c])
	out = {"maps": {"p2p": p2p, "o2c": o2c}}
	for key, m, rows in (("p2p", p2p, P2P), ("o2c", o2c, O2C)):
		out[f"{key}_library"] = _adopt(m)
		out[f"{key}_tests"] = _tests(m, rows)
	out["tags"] = _tag(p2p)
	out["p2p_scan"] = artefacts.scan(p2p)
	out["o2c_scan"] = artefacts.scan(o2c)
	out["links"] = _links(p2p, P2P_LINKS) + _links(o2c, O2C_LINKS)
	out["built"] = _built(p2p) + _built(o2c)
	out["packs"] = {key: {"A": _signed(_sign(m, "A")), "B": _signed(_sign_b(m))} for key, m in (("p2p", p2p), ("o2c", o2c))}
	out["p2p_run"] = _p2p_run(p2p, tester, owner)
	out["o2c_run"] = _o2c_run(o2c, tester, owner)
	frappe.set_user("Administrator")
	if commit:
		frappe.db.commit()  # nosemgrep: demo data is committed on purpose
	return out


def _refuse_changed_designs(maps: list) -> None:
	"""Before setup changes anything (R125): the latest signed A and B of each demo design must be the demo's own and the
	design must still rebuild to them, else the demo would sign someone else's unreviewed edits."""
	changed = [why for m in maps for why in (_changed_since_demo(m, stage) for stage in ("A", "B")) if why]
	if changed:
		frappe.throw(f"design changed since demo signed it: {'; '.join(changed)}; re-run with force_resign=True")


def _changed_since_demo(map: str, stage: str) -> str | None:
	last = frappe.get_all(PACK, filters={"process_map": map, "stage": stage, "status": "Signed"}, fields=["name", "version", "snapshot", "content_hash"], order_by="creation desc", limit=1)
	if not last or not last[0].snapshot:
		return None  # nothing signed yet: nobody's approval to protect
	pack = last[0]
	label = f"{frappe.db.get_value('Flowlane Process Map', map, 'map_title') or map} stage {stage} v{pack.version} ({pack.name})"
	if not _demo_signed(pack.name):
		return f"{label} was signed outside the demo"
	stored = json.loads(pack.snapshot)
	built = build_snapshot(map, **rebuild_args(stored))
	if content_hash(built) == pack.content_hash:
		return None
	return f"{label}: {_diff_summary(diff_snapshots(stored, built))}{_last_edit(map)}"


def _demo_signed(pack: str) -> bool:
	"""In the manifest, or (signed before the manifest kept packs) every signatory is the demo approver."""
	if pack in manifest()["packs"]:
		return True
	sigs = frappe.get_all("Intel Signatory", filters={"parent": pack, "parenttype": PACK}, fields=["user", "designation"])
	return bool(sigs) and all(s.user == "Administrator" and s.designation == DEMO_DESIGNATION for s in sigs)


def _diff_summary(diff: dict) -> str:
	parts = []
	for section in diff["added"]:
		counts = [f"{sign}{len(diff[kind][section])}" for kind, sign in (("added", "+"), ("removed", "-"), ("changed", "~")) if diff[kind][section]]
		if counts:
			parts.append(f"{section} {' '.join(counts)}")
	if diff.get("step_cards"):
		parts.append(f"step cards ~{len(diff['step_cards'])}")
	return ", ".join(parts) or "snapshot differs"


def _last_edit(map: str) -> str:
	who, when = frappe.db.get_value("Flowlane Process Map", map, ["modified_by", "modified"])
	return f" (design last saved by {who} at {when})"


def _signed(result: dict) -> dict:
	"""Remember a pack the demo signed (not one it found already signed)."""
	if result.get("pack") and result.get("note") != "already signed":
		_remember("packs", result["pack"])
	return result


def _users() -> tuple[str, str]:
	tester, owner = user_email(TESTER), user_email(OWNER)
	for u in (tester, owner):
		if not frappe.db.exists("User", u):
			frappe.throw(f"{u} is missing: run the demo generator first")
	if uat.APPROVER_ROLE not in frappe.get_roles(owner):
		frappe.get_doc("User", owner).add_roles(uat.APPROVER_ROLE)
	return tester, owner


def _code(map: str) -> str:
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_company"], as_dict=True)
	return f"{ids.client_code(m.intel_company)}-{m.intel_cycle}"


def _adopt(map: str) -> dict:
	"""The library's standard tests for the design's paths; the demo makes the ones it created Ready."""
	have = set(frappe.get_all(TEST, filters={"process_map": map, "kind": "Standard"}, pluck="name"))
	result = library.adopt(map)
	for name in frappe.get_all(TEST, filters={"process_map": map, "kind": "Standard"}, pluck="name"):
		if name not in have:
			_remember("tests", name)
	mine = set(manifest()["tests"])
	for name in frappe.get_all(TEST, filters={"process_map": map, "kind": "Standard", "status": "Draft"}, pluck="name"):
		if name in mine:
			api.save_test({"name": name, "status": "Ready"})
	return {k: result[k] for k in ("created", "refreshed")}


def _tests(map: str, rows: list) -> list[str]:
	code, out = _code(map), []
	for key, kind, title, scenario, data, chain in rows:
		ref = f"{code}-{key}"
		gap = frappe.db.get_value(GAP, {"gap_id": ref}) if "-G" in key else None
		req = None if gap else frappe.db.get_value(REQUIREMENT, {"req_id": ref})
		name = frappe.db.get_value(TEST, {"process_map": map, "title": title, "status": ["!=", "Retired"]})
		if not name:
			doc = {"process_map": map, "kind": kind, "gap": gap, "requirement": req, "title": title, "scenario": scenario, "test_data": data, "expected_chain": chain, "status": "Ready"}
			name = api.save_test({k: v for k, v in doc.items() if v is not None})["name"]
			_remember("tests", name)
		elif frappe.db.get_value(TEST, name, "status") == "Draft" and _legacy(name):
			api.save_test({"name": name, "status": "Ready"})  # the migrated gap-list tests (T001a, T002a): reviewed, kept as written
		out.append(frappe.db.get_value(TEST, name, "test_id"))
	return out


def _legacy(test: str) -> bool:
	gap = frappe.db.get_value(TEST, test, "gap")
	return bool(gap and frappe.db.get_value(GAP, gap, "legacy"))


def _tag(map: str) -> list[str]:
	"""Put the G-ID in the record's free text (a trailing comment in code), as a builder would."""
	code, out = _code(map), []
	for doctype, name, field, key in TAGS:
		if not frappe.db.exists(doctype, name):
			continue
		tag = f"{code}-{key}"
		text = frappe.db.get_value(doctype, name, field) or ""
		if tag in text:
			continue
		if field == "script":
			text = f"{text.rstrip()}\n{'#' if doctype == 'Server Script' else '//'} {tag}\n"
		else:
			text = f"{text.strip()} ({tag})".strip()
		frappe.db.set_value(doctype, name, field, text)  # Server Scripts stay disabled: the text is edited, not run
		out.append(f"{doctype} {name}: {tag}")
	return out


def _links(map: str, rows: list) -> list[str]:
	code, have, out = _code(map), _have(map), []
	for key, kind, ref_doctype, ref_name, note in rows:
		gap_id = f"{code}-{key}"
		if (gap_id, kind, ref_name) in have or (gap_id, kind, note) in have:
			continue
		if ref_doctype not in (None, "Other", artefacts.CODE) and not frappe.db.exists(ref_doctype, ref_name):
			continue
		made = artefacts.link(gap_id, kind, ref_doctype, ref_name, note, "feature/portal-sync" if kind == "Commit" else "")
		_remember("artefacts", made["name"])
		out.append(f"{gap_id}: {kind} {ref_name or note}")
	return out


def _have(map: str) -> set:
	rows = frappe.get_all(artefacts.ARTEFACT, filters={"process_map": map}, fields=["gap_id", "artefact_type", "ref_name", "note"])
	return {(r.gap_id, r.artefact_type, v) for r in rows for v in (r.ref_name, r.note) if v}


def _built(map: str) -> list[str]:
	"""Gap elements with an artefact are Built (a builder field: no signed hash changes)."""
	done = set(frappe.get_all(artefacts.ARTEFACT, filters={"process_map": map}, pluck="gap"))
	out = []
	for e in frappe.get_all(GAP, filters={"process_map": map, "requirement": ["is", "set"], "status": "Open", "name": ["in", list(done) or [""]]}, fields=["name", "gap_id"]):
		api.save_gap_element({"name": e.name, "status": "Built"})
		out.append(e.gap_id)
	return out


def _sign_b(map: str) -> dict:
	"""Stage B at the current schema: a B signed before Plan 12 (schema 3, no tests) still rebuilds at its own schema,
	so register_demo._sign would keep it; the demo re-signs it once so the tests are part of the signed pack."""
	current = _current_b(map)
	if current and json.loads(frappe.db.get_value("Intel Signed Pack", current, "snapshot")).get("schema", 0) >= SNAPSHOT_SCHEMA:
		return {"pack": current, "note": "already signed"}
	return _sign_now(map)


def _sign_now(map: str) -> dict:
	from flowlane.intel.api import pack as pack_api
	from flowlane.intel.signoff import pack as pack_module

	scopes = pack_api.prepare_submit(map, "B")["scopes"]
	pack = pack_module.submit_for_review(map, [{"scope": sc, "user": "Administrator", "designation": "Demo approver"} for sc in scopes], stage="B")
	for scope in frappe.get_all("Intel Signatory", filters={"parent": pack, "parenttype": pack_module.PACK, "status": "Pending"}, pluck="scope"):
		pack_module.act(pack, scope, "Approve", "Demo data: approved by Administrator")
	return {"pack": pack, "version": frappe.db.get_value(pack_module.PACK, pack, "version"), "status": frappe.db.get_value(pack_module.PACK, pack, "status")}


def _run(map: str, title: str, owner: str) -> str:
	name = frappe.db.get_value(RUN, {"process_map": map, "title": title, "status": ["!=", "Abandoned"]})
	if name:
		return name
	name = api.save_run({"process_map": map, "title": title, "environment": "UAT copy of production", "window_from": WINDOW[0], "window_to": WINDOW[1], "business_owner": owner})["name"]
	_remember("runs", name)
	return name


def _tick_manual(run: str) -> None:
	doc = frappe.get_doc(RUN, run)
	rows = [c.as_dict() for c in doc.criteria]
	for c in rows:
		if not c["auto_key"] and c["text"] != uat.OWNER_ACCEPTS:
			c["met"] = 1
	api.save_run({"name": run, "criteria": rows})


def _p2p_run(map: str, tester: str, owner: str) -> dict:
	run = _run(map, P2P_RUN, owner)
	if frappe.db.get_value(RUN, run, "status") == "Planned":
		_tick_manual(run)
		uat.start(run, {"*": tester})
	doc = frappe.get_doc(RUN, run)
	if doc.status != "Signed":
		ids = [r.test_id for r in doc.results]
		by_title = lambda t: frappe.db.get_value(TEST, {"process_map": map, "title": t, "status": "Ready"}, "test_id")  # noqa: E731
		blocked = by_title("Capex PO within budget goes through")  # DEF-101 (P2): failed, fixed, re-tested
		p3 = by_title("Capex block on the PO print")  # a P3 accepted with an exception note
		chain_test = by_title("PO from an approved material request")  # mined evidence from the event log
		frappe.set_user(tester)
		try:
			for i, test_id in enumerate(ids):
				day = f"2026-11-{17 + i % 10:02d}"
				row = next(r for r in frappe.get_doc(RUN, run).results if r.test_id == test_id)
				if row.result != "Not run":
					continue
				if test_id == blocked:
					uat.record(run, test_id, "Fail", "PO for 1,20,000 refused although 2,00,000 was left", "DEF-101", "P2", tested_on="2026-11-18")
					uat.record(run, test_id, "Pass", "Re-tested after the DEF-101 fix: PO submitted", "DEF-101", "P2", tested_on="2026-11-24")
				elif test_id == p3:
					uat.record(run, test_id, "Fail", "Budget code prints below the footer on two-page POs", "DEF-104", "P3", tested_on="2026-11-20")
				else:
					uat.record(run, test_id, "Pass", "As expected", tested_on=day)
			if chain_test:
				uat.uat_evidence(run, chain_test)
		finally:
			frappe.set_user("Administrator")
		frappe.set_user(owner)
		try:
			if p3:  # R117: the business owner, not the tester, accepts the P3
				uat.accept_exception(run, p3, "Accepted for go-live: fix in the first support release")
			uat.sign(run)
		finally:
			frappe.set_user("Administrator")
	doc = frappe.get_doc(RUN, run)
	return {"run": run, "run_id": doc.run_id, "status": doc.status, "results": len(doc.results)}


def _o2c_run(map: str, tester: str, owner: str) -> dict:
	run = _run(map, O2C_RUN, owner)
	if frappe.db.get_value(RUN, run, "status") == "Planned":
		_tick_manual(run)
		uat.start(run, {"*": tester})
	doc = frappe.get_doc(RUN, run)
	pending = [r.test_id for r in doc.results if r.result == "Not run"]
	frappe.set_user(tester)
	try:
		for i, test_id in enumerate(pending[:-2]):  # two stay Not run: the run is In Progress
			uat.record(run, test_id, "Pass", "As expected", tested_on=f"2026-11-{20 + i % 8:02d}")
	finally:
		frappe.set_user("Administrator")
	doc = frappe.get_doc(RUN, run)
	return {"run": run, "run_id": doc.run_id, "status": doc.status, "not_run": [r.test_id for r in doc.results if r.result == "Not run"]}


def teardown(commit: bool = True) -> dict:
	"""Delete exactly what setup recorded in its manifest (R122). Kept: tests any B pack holds (whatever its status),
	migrated (legacy) tests, a manifest name whose record no longer looks like the demo's (R125), everything not in the
	manifest. Tags stay in the records (signed A packs include them),
	Priya keeps the Intel Approver role. Packs are never removed."""
	frappe.set_user("Administrator")
	data = manifest()
	maps = [_map("P2P", TRADING), _map("O2C", TRADING)]
	held = set()
	for snap in frappe.get_all("Intel Signed Pack", filters={"process_map": ["in", maps], "stage": "B"}, pluck="snapshot"):
		held |= {t["test_id"] for t in json.loads(snap or "{}").get("tests", [])}
	removed, kept = {"runs": 0, "artefacts": 0, "tests": 0}, {"runs": [], "artefacts": [], "tests": [], "packs": data["packs"]}
	previous = frappe.flags.get(PURGE_FLAG)
	frappe.flags[PURGE_FLAG] = True
	try:
		with intel_write():
			for name in data["runs"]:
				if _still_demo(RUN, name, maps, lambda r: r.title in (P2P_RUN, O2C_RUN)):
					frappe.delete_doc(RUN, name, ignore_permissions=True, force=True)
					removed["runs"] += 1
			for name in data["artefacts"]:
				if _still_demo(artefacts.ARTEFACT, name, maps):
					frappe.delete_doc(artefacts.ARTEFACT, name, ignore_permissions=True, force=True)
					removed["artefacts"] += 1
			titles = {row[2] for row in P2P + O2C}
			for name in data["tests"]:
				if not _still_demo(TEST, name, maps, lambda t: t.kind == "Standard" or t.title in titles):
					continue
				if frappe.db.get_value(TEST, name, "test_id") in held or _legacy(name):
					kept["tests"].append(name)
					continue
				frappe.delete_doc(TEST, name, ignore_permissions=True, force=True)
				removed["tests"] += 1
			_reset_run_series(maps)
	finally:
		frappe.flags[PURGE_FLAG] = previous
	frappe.db.set_default(MANIFEST, json.dumps(kept))
	if commit:
		frappe.db.commit()  # nosemgrep: demo data
	return removed


def _still_demo(doctype: str, name: str, maps: list, looks=None) -> bool:
	"""A manifest name is deleted only while its record still looks like the demo's (R125): on a demo design, made by
	Administrator (setup runs as Administrator) and, for runs and tests, with a demo title. A reissued name is kept."""
	fields = ["process_map", "owner", *(["title"] if doctype in (RUN, TEST) else []), *(["kind"] if doctype == TEST else [])]
	doc = frappe.db.get_value(doctype, name, fields, as_dict=True)
	return bool(doc and doc.process_map in maps and doc.owner == "Administrator" and (looks is None or looks(doc)))


def _reset_run_series(maps: list) -> None:
	"""The next run of a design continues after its highest remaining run (run IDs are in no signed pack)."""
	for m in maps:
		prefix = f"{_code(m)}-UAT"
		left = [int(r[len(prefix):]) for r in frappe.get_all(RUN, filters={"process_map": m}, pluck="run_id") if r[len(prefix):].isdigit()]
		frappe.db.sql("update `tabSeries` set current = %s where name = %s", (max(left, default=0), prefix))
