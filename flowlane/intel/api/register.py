"""Whitelisted endpoints behind the requirement register (Plan 11): register rows, gap elements, proposals, approval."""

import json

import frappe

from flowlane.intel.api import design as design_api
from flowlane.intel.api import scope
from flowlane.intel.api.design import READ_ROLES, WRITE_ROLES
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import fixtypes
from flowlane.intel.register import requirement as req_module
from flowlane.intel.register.requirement import GAP, REQUIREMENT

REQ_READ_ONLY = ("req_id", "seq", "client_code", "cycle", "company", "lane", "last_gap_no", "last_test_letter", "step_code")
# server-set fields (C1, I7); `requirement` is accepted on insert only (it cannot change afterwards)
GAP_READ_ONLY = tuple(f for f in req_module.GAP_SERVER_FIELDS if f != "requirement") + ("map_step", "gap_type", "process_map")
LIVE = ("Open", "Built", "Verified")
SOURCES = ("Consultant", "Client", "Proposed from site")  # "Migrated" is set by the migration only


def _can_read() -> None:
	frappe.only_for(READ_ROLES)


def _can_write() -> None:
	frappe.only_for(WRITE_ROLES)


def _intel_map(map: str) -> frappe._dict:
	"""The design, refused when a Company User Permission keeps the user off its company (I2: same as packs)."""
	m = design_api._intel_map(map)
	scope.check_company(m.intel_company)
	return m


def _values(doc) -> dict:
	return frappe.parse_json(doc) if isinstance(doc, str) else dict(doc)


# ---------------------------------------------------------------- reading


@frappe.whitelist()
def list_register(map: str) -> dict:
	_can_read()
	m = _intel_map(map)
	reqs = frappe.get_all(REQUIREMENT, filters={"process_map": map}, fields=["*"], order_by="seq asc, creation asc")
	elements = frappe.get_all(GAP, filters={"process_map": map, "requirement": ["is", "set"]}, fields=["*"], order_by="creation asc")
	by_req: dict = {}
	for e in elements:
		e["needs"] = json.loads(e.needs) if e.needs else []
		e["size_warning"] = fixtypes.size_warning(e.fix_type, e.size)
		by_req.setdefault(e.requirement, []).append(e)
	steps = {
		s.name: s
		for s in frappe.get_all(
			"Flowlane Map Step", filters={"process_map": map}, fields=["name", "step_name", "intel_step_code", "lane_role", "erpnext_doctype", "step_id"]
		)
	}
	tests: dict = {}
	for t in frappe.get_all("Intel Acceptance Test", filters={"process_map": map, "status": ["!=", "Retired"], "requirement": ["is", "set"]}, fields=["requirement", "status"]):
		tests.setdefault(t.requirement, {"Draft": 0, "Ready": 0})[t.status] += 1
	rows, effort = [], []
	for r in reqs:
		live = [e for e in by_req.get(r.name, []) if e.status in LIVE]
		r["tests"] = tests.get(r.name, {"Draft": 0, "Ready": 0})
		r["elements"] = by_req.get(r.name, [])
		r["step_name"] = steps[r.map_step].step_name if r.map_step in steps else None
		r["quality_warnings"] = req_module.quality_warnings(r.story)
		r["disposition_warnings"] = req_module.disposition_warnings(r.disposition, [(e.fix_type, e.tier) for e in live])
		r["t3_problems"] = [p for e in live for p in req_module.t3_problems(e, r)]
		rows.append(r)
		if r.disposition not in ("Rejected", "Parked"):
			effort += [{"moscow": r.moscow, "size": e.size} for e in live]
	return {
		"map": map,
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"can_write": design_api._has_write(),
		"can_approve": req_module.SENIOR_ROLE in frappe.get_roles(),
		"rows": rows,
		"steps": sorted(
			[{"name": s.name, "step_name": s.step_name, "step_code": s.intel_step_code, "lane": s.lane_role, "doctype": s.erpnext_doctype} for s in steps.values()],
			key=lambda s: s["step_code"] or "",
		),
		"effort_share": req_module.effort_share(effort),
		"fix_types": fix_type_meta(),
		"needs": [{"need": k, "code": v, "label": fixtypes.NEED_LABELS[k]} for k, v in fixtypes.NEEDS.items()],
	}


def fix_type_meta() -> list[dict]:
	return [
		{"code": f.code, "label": f.label, "tiers": list(f.tiers), "sizes": list(f.sizes), "note": fixtypes.ONGOING_NOTE.get(f.code)}
		for f in fixtypes.FIX_TYPES.values()
	]


# ---------------------------------------------------------------- requirements


@frappe.whitelist(methods=["POST"])
def save_requirement(doc) -> dict:
	_can_write()
	values = {k: v for k, v in _values(doc).items() if k not in REQ_READ_ONLY}
	if values.get("source") not in (None, *SOURCES):
		frappe.throw(frappe._("Source must be one of {0}").format(", ".join(SOURCES)))
	if values.get("name"):
		row = frappe.get_doc(REQUIREMENT, values.pop("name"))
		_intel_map(row.process_map)
		values.pop("process_map", None)
		row.update({k: v for k, v in values.items() if k != "doctype"})
	else:
		_intel_map(values.get("process_map"))
		values.setdefault("source", "Consultant")
		row = frappe.get_doc({**values, "doctype": REQUIREMENT})
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist(methods=["POST"])
def reject_requirement(name: str, reason: str) -> dict:
	"""A requirement is never deleted (its ID is never reused): it is Rejected with a reason."""
	_can_write()
	row = frappe.get_doc(REQUIREMENT, name)
	_intel_map(row.process_map)
	row.disposition, row.reject_reason = "Rejected", reason
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


# ---------------------------------------------------------------- gap elements


@frappe.whitelist(methods=["POST"])
def save_gap_element(doc) -> dict:
	"""`needs` (list) and `evidence_keys` (step-card customisation keys) refresh the stored proposal and its basis."""
	_can_write()
	values = _values(doc)
	evidence_keys = values.pop("evidence_keys", None)
	values = {k: v for k, v in values.items() if k not in GAP_READ_ONLY}
	stored = json.loads(frappe.db.get_value(GAP, values["name"], "needs") or "[]") if values.get("name") else []
	if values.get("name"):
		row = frappe.get_doc(GAP, values.pop("name"))
		_intel_map(row.process_map)
		if not row.requirement:
			frappe.throw(frappe._("{0} is not a register element").format(row.name))
		values.pop("requirement", None)
		row.update({k: v for k, v in values.items() if k != "doctype"})
	else:
		req = frappe.get_doc(REQUIREMENT, values.get("requirement"))
		_intel_map(req.process_map)
		row = frappe.get_doc({**values, "doctype": GAP, "process_map": req.process_map, "status": "Open"})
	needs_changed = values.get("needs") is not None and sorted(values["needs"]) != sorted(stored)
	if needs_changed or evidence_keys:  # an edit that does not touch them keeps the stored proposal and its basis
		needs = values.get("needs") if values.get("needs") is not None else stored
		proposal = fixtypes.propose_fix_type(needs, _evidence(row.requirement, evidence_keys or []))
		row.needs = json.dumps(needs)
		row.proposed_fix_type = proposal["code"] if proposal else None
		row.proposal_basis = "\n".join(proposal["basis"]) if proposal else None
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist(methods=["POST"])
def withdraw_gap_element(name: str) -> dict:
	_can_write()
	row = frappe.get_doc(GAP, name)
	_intel_map(row.process_map)
	if not row.gap_id:
		frappe.throw(frappe._("{0} is not a register element").format(name))
	row.status = "Withdrawn"
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist()
def propose(requirement: str, needs=None, evidence_keys=None) -> dict | None:
	_can_read()
	req = frappe.get_doc(REQUIREMENT, requirement)
	_intel_map(req.process_map)
	needs = frappe.parse_json(needs) if isinstance(needs, str) else (needs or [])
	keys = frappe.parse_json(evidence_keys) if isinstance(evidence_keys, str) else (evidence_keys or [])
	return fixtypes.propose_fix_type(needs, _evidence(requirement, keys))


@frappe.whitelist()
def step_evidence(requirement: str) -> list[dict]:
	"""The non-Standard step-card items of the requirement's step: what the element form offers as evidence."""
	_can_read()
	req = frappe.get_doc(REQUIREMENT, requirement)
	_intel_map(req.process_map)
	return [{**i, "need": fixtypes.need_from_item(i)} for i in _step_items(req.map_step)]


def _evidence(requirement: str | None, keys: list) -> list[dict]:
	if not keys or not requirement:
		return []
	items = _step_items(frappe.db.get_value(REQUIREMENT, requirement, "map_step"))
	wanted = set(keys)
	return [i for i in items if i.get("key") in wanted]


def _step_items(map_step: str | None) -> list[dict]:
	doctype = map_step and frappe.db.get_value("Flowlane Map Step", map_step, "erpnext_doctype")
	if not doctype or not frappe.db.exists("DocType", doctype):
		return []
	return _customisations(doctype)


def _customisations(doctype: str) -> list[dict]:
	from flowlane.intel.stepcard import card

	return card.customisations(card.get_card(doctype))


@frappe.whitelist(methods=["POST"])
def approve_gap(gap_id: str, decision: str, comment: str = "") -> dict:
	_can_read()
	name = frappe.db.get_value(GAP, {"gap_id": gap_id}) or (gap_id if frappe.db.exists(GAP, gap_id) else None)
	if name:  # by G-ID or by document name: the same company check on the element that will be approved
		_intel_map(frappe.db.get_value(GAP, name, "process_map"))
	return req_module.approve_gap(gap_id, decision, comment)


# ---------------------------------------------------------------- proposals from the site


@frappe.whitelist()
def draft_from_site(map: str) -> list[dict]:
	"""The non-Standard customisations of each design step as unsaved Config / Gap proposals: one per step and business
	need, with the proposed fix type and the evidence keys. Never saved here; the consultant picks what to keep."""
	_can_read()
	_intel_map(map)
	steps = frappe.get_all(
		"Flowlane Map Step",
		filters={"process_map": map, "erpnext_doctype": ["is", "set"]},
		fields=["name", "step_name", "erpnext_doctype", "intel_step_code", "lane_role"],
		order_by="sequence asc",
	)
	out, seen = [], set()
	for s in steps:
		if s.erpnext_doctype in seen or not frappe.db.exists("DocType", s.erpnext_doctype):
			continue
		seen.add(s.erpnext_doctype)  # sub-typed steps share their DocType's card: propose once, on the first step
		by_need: dict = {}
		for item in _customisations(s.erpnext_doctype):
			need = fixtypes.need_from_item(item)
			if need:
				by_need.setdefault(need, []).append(item)
		for need, items in sorted(by_need.items(), key=lambda kv: fixtypes.ORDER[fixtypes.NEEDS[kv[0]]]):
			proposal = fixtypes.propose_fix_type([need], items)
			tier = proposal["tier"]
			out.append(
				{
					"map_step": s.name,
					"step_code": s.intel_step_code,
					"step_name": s.step_name,
					"lane": s.lane_role,
					"disposition": "Config" if tier in ("T0", "T1") else "Gap",
					"story": f"As {s.lane_role} I want {fixtypes.NEED_LABELS[need].lower()} on {s.step_name} so that …",
					"need": need,
					"fix_type": proposal["code"],
					"tier": tier,
					"size": proposal["size"],
					"basis": proposal["basis"],
					"evidence_keys": [i.get("key") for i in items if i.get("key")],
					"evidence": [f"{i['kind']}: {i['label']}" for i in items],
					"source": "Proposed from site",
				}
			)
	return out


# ---------------------------------------------------------------- document views (§3), context (§1), decisions (§14)


@frappe.whitelist()
def get_document(map: str, view: str = "client", pack: str | None = None) -> dict:
	"""Client view (pinned to a stage-A pack, or the live draft) or builder view (always live, consultants only)."""
	_can_read()
	_intel_map(map)
	if view in ("builder", "audit"):
		_can_write()
	if pack:
		_readable_pack_of(map, pack)
	from flowlane.intel.register import document

	return document.document_model(map, view, pack or None)


def _readable_pack_of(map: str, pack: str) -> None:
	"""A pinned view reads a pack: the same read check as the pack page (I2)."""
	from flowlane.intel.api.pack import _readable_pack

	if _readable_pack(pack).process_map != map:
		frappe.throw(frappe._("Pack {0} is not a pack of this design").format(pack))


@frappe.whitelist(methods=["POST"])
def download_document_pdf(map: str, pack: str | None = None) -> None:
	"""The client view as a PDF, streamed as a download (POST: rendering is expensive)."""
	_can_read()
	_intel_map(map)
	if pack:
		_readable_pack_of(map, pack)
	from flowlane.intel.signoff.pdf import render_document_pdf

	cycle, company = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_company"])
	frappe.local.response.filename = frappe.scrub(f"{cycle}-{company}-client-view") + ".pdf"
	frappe.local.response.filecontent = render_document_pdf(map, pack or None)
	frappe.local.response.type = "download"


@frappe.whitelist(methods=["POST"])
def save_context(doc) -> dict:
	return _scoped_save("context", doc)


@frappe.whitelist(methods=["POST"])
def delete_context(name: str) -> None:
	_intel_map(frappe.db.get_value("Intel Context Item", name, "process_map"))
	design_api._delete("context", name)


@frappe.whitelist(methods=["POST"])
def save_decision(doc) -> dict:
	return _scoped_save("decision", doc)


@frappe.whitelist(methods=["POST"])
def delete_decision(name: str) -> None:
	_intel_map(frappe.db.get_value("Intel Decision", name, "process_map"))
	design_api._delete("decision", name)


def _scoped_save(kind: str, doc) -> dict:
	values = _values(doc)
	map = frappe.db.get_value(design_api.ENTITIES[kind], values["name"], "process_map") if values.get("name") else values.get("process_map")
	_intel_map(map)
	return design_api._save(kind, values)


def register_summary(map: str) -> dict:
	"""The designer's Register tab: counts by disposition and each requirement with its live elements."""
	reqs = frappe.get_all(REQUIREMENT, filters={"process_map": map}, fields=["name", "req_id", "story", "disposition", "step_code"], order_by="seq asc")
	elements = frappe.get_all(
		GAP,
		filters={"process_map": map, "requirement": ["is", "set"], "status": ["in", LIVE]},
		fields=["gap_id", "requirement", "fix_type", "tier", "size", "approval_status"],
		order_by="creation asc",
	)
	by_req: dict = {}
	for e in elements:
		by_req.setdefault(e.requirement, []).append(e)
	counts: dict = {}
	for r in reqs:
		counts[r.disposition] = counts.get(r.disposition, 0) + 1
	return {
		"requirements": len(reqs),
		"elements": len(elements),
		"unapproved": sum(1 for e in elements if e.approval_status != "Approved"),
		"counts": counts,
		"rows": [{"req_id": r.req_id, "story": r.story, "step_code": r.step_code, "disposition": r.disposition, "elements": by_req.get(r.name, [])} for r in reqs],
	}


# ---------------------------------------------------------------- acceptance tests (Plan 12)

TEST = "Intel Acceptance Test"
TEST_READ_ONLY = ("test_id", "negative", "step_code")
TEST_FIELDS = ["name", "test_id", "kind", "status", "title", "requirement", "gap", "std_test", "variant", "step_code", "scenario", "test_data", "expected_chain", "negative", "modified"]


@frappe.whitelist()
def list_tests(map: str) -> dict:
	"""The design's tests with what they trace to, plus the requirements, elements and steps the editor offers."""
	_can_read()
	m = _intel_map(map)
	tests = frappe.get_all(TEST, filters={"process_map": map}, fields=TEST_FIELDS, order_by="test_id asc")
	reqs = frappe.get_all(REQUIREMENT, filters={"process_map": map}, fields=["name", "req_id", "story", "step_code", "moscow", "disposition"], order_by="seq asc")
	elements = frappe.get_all(GAP, filters={"process_map": map, "requirement": ["is", "set"]}, fields=["name", "gap_id", "requirement", "title", "status", "fix_type"], order_by="gap_id asc")
	steps = frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["step_id", "step_name", "intel_step_code", "erpnext_doctype"], order_by="intel_step_code asc")
	gap_ids = {e.name: e.gap_id for e in elements}
	builder = design_api._has_write()
	if not builder:  # read roles see the tests as signed: no drafts, no builder-only expected chain (R112)
		tests = [t for t in tests if t.status != "Draft"]
	for t in tests:
		t["gap_id"] = gap_ids.get(t.gap)
		t["expected_chain"] = json.loads(t.expected_chain) if t.expected_chain and builder else []
	return {
		"map": map,
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"can_write": design_api._has_write(),
		"tests": tests,
		"requirements": reqs,
		"elements": elements,
		"steps": [{"step_id": s.step_id, "name": s.step_name, "step_code": s.intel_step_code, "doctype": s.erpnext_doctype} for s in steps],
	}


@frappe.whitelist(methods=["POST"])
def save_test(doc) -> dict:
	_can_write()
	values = {k: v for k, v in _values(doc).items() if k not in TEST_READ_ONLY and k != "doctype"}
	if isinstance(values.get("expected_chain"), list):
		values["expected_chain"] = json.dumps(values["expected_chain"])
	if values.get("name"):
		row = frappe.get_doc(TEST, values.pop("name"))
		_intel_map(row.process_map)
		values.pop("process_map", None)
		row.update(values)
	else:
		_intel_map(values.get("process_map"))
		row = frappe.get_doc({**values, "doctype": TEST})
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist(methods=["POST"])
def retire_test(name: str) -> dict:
	"""A test is never deleted (its ID is never reused): it is retired."""
	_can_write()
	row = frappe.get_doc(TEST, name)
	_intel_map(row.process_map)
	row.status = "Retired"
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist()
def parse_scenario(text: str) -> dict:
	"""For the editor's live check: the parsed parts and canonical text, or the error and its line."""
	_can_read()
	from flowlane.intel.acceptance import gherkin

	try:
		s = gherkin.parse(text)
	except gherkin.GherkinError as e:
		return {"ok": False, "error": e.message, "line": e.line}
	return {"ok": True, "scenario": gherkin.as_dict(s), "canonical": gherkin.render(s), "negative": gherkin.is_negative(s)}


@frappe.whitelist(methods=["POST"])
def adopt_standard_tests(map: str) -> dict:
	"""The library's standard tests for the design's variants and steps, rendered with its values (Draft instances are
	refreshed, Ready ones left alone)."""
	_can_write()
	_intel_map(map)
	from flowlane.intel.acceptance import library

	return library.adopt(map)


@frappe.whitelist()
def list_library(cycle: str) -> dict:
	_can_read()
	from flowlane.intel.acceptance import library

	rows = frappe.get_all(
		library.STD,
		filters={"cycle": cycle},
		fields=["std_id", "variant", "title", "scenario_template", "expected_chain", "negative", "source", "retired", "step_node"],
		order_by="std_id asc",
	)
	for r in rows:
		r["expected_chain"] = json.loads(r.expected_chain) if r.expected_chain else []
	return {"cycle": cycle, "tests": rows}


# ---------------------------------------------------------------- build artefacts (Plan 12)

ARTEFACT = "Intel Build Artefact"


@frappe.whitelist()
def list_artefacts(map: str) -> list[dict]:
	_can_write()  # builder-only, like the audit view (R121)
	_intel_map(map)
	return frappe.get_all(
		ARTEFACT,
		filters={"process_map": map},
		fields=["name", "gap", "gap_id", "artefact_type", "ref_doctype", "ref_name", "commit_ref", "found_by", "note"],
		order_by="gap_id asc, ref_doctype asc, ref_name asc",
	)


@frappe.whitelist(methods=["POST"])
def scan_artefacts(map: str) -> dict:
	_can_write()
	_intel_map(map)
	from flowlane.intel.acceptance import artefacts

	return artefacts.scan(map)


@frappe.whitelist(methods=["POST"])
def link_artefact(gap_id: str, artefact_type: str, ref_doctype: str | None = None, ref_name: str | None = None, note: str = "", commit_ref: str = "") -> dict:
	_can_write()
	map = frappe.db.get_value(GAP, {"gap_id": gap_id}, "process_map")
	if not map:
		frappe.throw(frappe._("Gap element {0} not found").format(gap_id))
	_intel_map(map)
	from flowlane.intel.acceptance import artefacts

	return artefacts.link(gap_id, artefact_type, ref_doctype, ref_name, note, commit_ref)


@frappe.whitelist(methods=["POST"])
def unlink_artefact(name: str) -> None:
	_can_write()
	_intel_map(frappe.db.get_value(ARTEFACT, name, "process_map"))
	from flowlane.intel.acceptance import artefacts

	artefacts.unlink(name)


@frappe.whitelist()
def untagged_customisations(map: str) -> list[dict]:
	"""The design's customisations no artefact covers ("Undocumented"), each with one-click link suggestions; builder
	roles only (standard §8: orphan findings are sensitive, R121)."""
	_can_write()
	_intel_map(map)
	from flowlane.intel.acceptance import artefacts

	out = []
	for rec in artefacts.uncovered(map):
		ref_doctype, ref_name = rec["ref"]
		out.append(
			{
				"label": "Undocumented",
				"kind": rec["kind"],
				"name": rec["label"],
				"doctype": rec["doctype"],
				"origin": rec["origin"],
				"ref_doctype": ref_doctype,
				"ref_name": ref_name,
				"artefact_type": ref_doctype if ref_doctype in artefacts.TYPES else "Other",
				"items": rec["items"],
				"suggestions": artefacts.suggestions(map, rec),
			}
		)
	return out


# ---------------------------------------------------------------- UAT runs (Plan 12)

RUN = "Intel UAT Run"
RUN_FIELDS = ["name", "run_id", "title", "status", "environment", "window_from", "window_to", "business_owner", "a_pack", "b_pack", "started_on", "signed_on", "results_hash"]


def _run(run: str) -> frappe._dict:
	"""The run, readable by Intel roles of its company and by its own testers and business owner."""
	row = frappe.db.get_value(RUN, run, ["name", "process_map", "business_owner"], as_dict=True)
	if not row:
		frappe.throw(frappe._("UAT run {0} not found").format(run))
	user = frappe.session.user
	if not set(frappe.get_roles()) & set(READ_ROLES) and user != row.business_owner and not frappe.db.exists("Intel UAT Result", {"parent": run, "tester": user}):
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
	_intel_map(row.process_map)
	return row


@frappe.whitelist()
def list_runs(map: str) -> dict:
	_can_read()
	m = _intel_map(map)
	runs = frappe.get_all(RUN, filters={"process_map": map}, fields=RUN_FIELDS, order_by="creation desc")
	for r in runs:
		counts = frappe.db.sql("select result, count(*) from `tabIntel UAT Result` where parent = %s group by result", r.name)
		r["counts"] = dict(counts)
	return {"map": map, "cycle": m.intel_cycle, "company": m.intel_company, "can_write": design_api._has_write(), "runs": runs}


@frappe.whitelist()
def get_run(run: str) -> dict:
	"""The run with its criteria (auto ones evaluated now while it is planned or open) and results; `mine` marks the
	rows the current user may record."""
	_run(run)
	from flowlane.intel.acceptance import uat

	doc = frappe.get_doc(RUN, run)
	if doc.status not in ("Signed", "Abandoned"):
		uat.evaluate_criteria(doc)  # shown, not saved
	tests = {t.name: t for t in frappe.get_all(TEST, filters={"name": ["in", [r.test for r in doc.results] or [""]]}, fields=["name", "title", "status", "scenario", "test_data", "expected_chain", "kind", "negative"])}
	out = doc.as_dict()
	for r in out["results"]:
		t = tests.get(r["test"]) or {}
		r.update({"title": t.get("title"), "test_status": t.get("status"), "scenario": t.get("scenario"), "test_data": t.get("test_data"), "kind": t.get("kind"), "has_chain": bool(t.get("expected_chain")), "mine": r["tester"] == frappe.session.user})
		r["mined_evidence"] = json.loads(r["mined_evidence"]) if r.get("mined_evidence") else None
	out["exit_findings"] = uat.exit_findings(out["results"]) if out["results"] else []
	if doc.status in ("In Progress", "Completed"):
		out["exit_findings"] += uat.sign_blockers(doc)
	out["intact"] = uat.intact(doc)  # signed: the stored rows still hash to the signature (R120)
	out["can_write"] = design_api._has_write()
	out["is_owner"] = frappe.session.user == doc.business_owner
	out["can_sign"] = out["is_owner"] and doc.status in ("In Progress", "Completed")
	out["session_user"] = frappe.session.user
	return out


@frappe.whitelist(methods=["POST"])
def save_run(doc) -> dict:
	"""Create a run or edit its header and manual criteria (consultants); results go through record_result."""
	_can_write()
	values = {k: v for k, v in _values(doc).items() if k not in ("run_id", "status", "a_pack", "b_pack", "started_on", "signed_on", "results_hash", "results", "doctype")}
	if values.get("name"):
		row = frappe.get_doc(RUN, values.pop("name"))
		_intel_map(row.process_map)
		values.pop("process_map", None)
		criteria = values.pop("criteria", None)
		row.update(values)
		if criteria is not None:
			row.set("criteria", criteria)
	else:
		_intel_map(values.get("process_map"))
		row = frappe.get_doc({**values, "doctype": RUN})
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist(methods=["POST"])
def start_run(run: str, testers=None) -> dict:
	_can_write()
	_run(run)
	from flowlane.intel.acceptance import uat

	return uat.start(run, frappe.parse_json(testers) if isinstance(testers, str) else testers)


@frappe.whitelist(methods=["POST"])
def record_result(run: str, test_id: str, result: str, evidence: str | None = None, defect_ref: str | None = None, defect_severity: str | None = None) -> dict:
	"""Only the row's tester (checked in uat.record), whatever their roles. A field sent empty is cleared; one not sent
	is kept."""
	_run(run)
	from flowlane.intel.acceptance import uat

	keep = lambda v: uat.KEEP if v is None else v  # noqa: E731
	return uat.record(run, test_id, result, keep(evidence), keep(defect_ref), keep(defect_severity))


@frappe.whitelist(methods=["POST"])
def accept_exception(run: str, test_id: str, note: str = "") -> dict:
	"""The business owner accepts an open P3 / P4 failure or a Blocked test (R117); an empty note withdraws it."""
	_run(run)
	from flowlane.intel.acceptance import uat

	return uat.accept_exception(run, test_id, note)


@frappe.whitelist(methods=["POST"])
def find_evidence(run: str, test_id: str) -> dict:
	_can_write()  # builder roles (R121): it reads the event log and writes the suggestion on the row
	_run(run)
	from flowlane.intel.acceptance import uat

	cases, note = uat.uat_evidence(run, test_id)
	return {"cases": cases, "note": note}


@frappe.whitelist(methods=["POST"])
def sign_run(run: str) -> dict:
	_run(run)
	from flowlane.intel.acceptance import uat

	return uat.sign(run)


@frappe.whitelist(methods=["POST"])
def reopen_run(run: str, reason: str) -> dict:
	_run(run)
	from flowlane.intel.acceptance import uat

	return uat.reopen(run, reason)


@frappe.whitelist(methods=["POST"])
def abandon_run(run: str) -> dict:
	_can_write()
	_run(run)
	from flowlane.intel.acceptance import uat

	return uat.abandon(run)


# ---------------------------------------------------------------- build completeness and traceability (Plan 12)


@frappe.whitelist()
def get_completeness(map: str) -> dict:
	"""The four automatic checks of standard §5 (+ T3 approval); orphan customisations are "Undocumented", info."""
	_can_write()
	_intel_map(map)
	from flowlane.intel.acceptance import completeness

	return completeness.summary(completeness.check(completeness.collect(map)))


@frappe.whitelist()
def get_trace(map: str) -> dict:
	_can_write()
	m = _intel_map(map)
	from flowlane.intel.acceptance import completeness, trace

	return {
		"map": map,
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"rows": trace.trace_rows(map),
		**completeness.summary(completeness.check(completeness.collect(map))),
	}


@frappe.whitelist()
def download_trace_csv(map: str) -> None:
	_can_write()
	m = _intel_map(map)
	from flowlane.intel.acceptance import trace

	frappe.local.response.filename = frappe.scrub(f"{m.intel_cycle}-{m.intel_company}-traceability") + ".csv"
	frappe.local.response.filecontent = trace.to_csv(trace.trace_rows(map))
	frappe.local.response.type = "download"


# ---------------------------------------------------------------- settings inventory (Plan 13, §5)

CHOICE = "Intel Setting Choice"
CHOICE_WRITABLE = ("chosen_value", "reason", "client_confirmed")  # decided_by is server-only (set when the value changes)
SETTING_BUILDER_ONLY = ("current_value", "value_origin", "origin", "site_differs", "settings_doctype", "fieldname", "decided_by")


@frappe.whitelist()
def get_settings(map: str) -> dict:
	"""The settings inventory of the design: AUTO current value, catalog recommendation, the client's choice."""
	from flowlane.intel.catalog import onebook, settings

	_can_read()
	m = _intel_map(map)
	info = onebook.design_info(map)
	builder = design_api._has_write()
	rows = settings.inventory(map) if info["curated"] else []
	if not builder:  # read-only roles see the business decision, not the site's current values (M2)
		rows = [{k: v for k, v in r.items() if k not in SETTING_BUILDER_ONLY} for r in rows]
	return {
		"map": map,
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"can_write": builder,
		"catalog": info,
		"rows": rows,
		"conflicts": settings.conflicts(map) if info["curated"] else [],
	}


@frappe.whitelist(methods=["POST"])
def save_setting_choice(doc) -> dict:
	_can_write()
	values = _values(doc)
	if values.get("name"):
		row = frappe.get_doc(CHOICE, values["name"])
		_intel_map(row.process_map)
		row.update({k: values[k] for k in CHOICE_WRITABLE if k in values})
	else:
		_intel_map(values.get("process_map"))
		row = frappe.get_doc({"doctype": CHOICE, "process_map": values.get("process_map"), "setting_item": values.get("setting_item"), **{k: values[k] for k in CHOICE_WRITABLE if k in values}})
	with intel_write():
		row.save(ignore_permissions=True)
	return row.as_dict()


@frappe.whitelist(methods=["POST"])
def resolve_setting_conflict(map: str, keep: str) -> dict:
	"""Keep one of the company's disagreeing choices for a setting field (I1); the others are deleted and every design
	of the company then shows (and signs) the kept one."""
	from flowlane.intel.catalog import settings

	_can_write()
	m = _intel_map(map)
	row = frappe.db.get_value(CHOICE, keep, ["company", "settings_doctype", "fieldname"], as_dict=True)
	if not row or row.company != m.intel_company:
		frappe.throw(frappe._("{0} is not a setting choice of {1}").format(keep, m.intel_company))
	return {"removed": settings.resolve_conflict(row.company, row.settings_doctype, row.fieldname, keep)}


@frappe.whitelist(methods=["POST"])
def draft_setting_choices(map: str) -> dict:
	from flowlane.intel.catalog import settings

	_can_write()
	_intel_map(map)
	return {"created": settings.draft_choices(map)}


# ---------------------------------------------------------------- inventories (Plan 13, §9–11)

OUTPUT_WRITABLE = ("use", "requirement", "notes", "step_code")
INTEGRATION_WRITABLE = ("direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_user", "owner_name", "step_code", "requirement", "status")
ENTITY_WRITABLE = ("label", "sequence", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method", "requirement")


def _save_row(doctype: str, values: dict, writable: tuple, create_keys: tuple = ()) -> frappe.model.document.Document:
	"""Update the writable fields of an existing row, or insert one (create keys + writable); server fields are ignored."""
	if values.get("name"):
		row = frappe.get_doc(doctype, values["name"])
		_intel_map(row.process_map)
		row.update({k: values[k] for k in writable if k in values})
	else:
		_intel_map(values.get("process_map"))
		row = frappe.get_doc({"doctype": doctype, "process_map": values.get("process_map"), **{k: values[k] for k in (*create_keys, *writable) if k in values}})
	with intel_write():
		row.save(ignore_permissions=True)
	return row


@frappe.whitelist()
def get_outputs(map: str) -> dict:
	"""§9: the AUTO inventory of the design's step DocTypes merged with its choices."""
	from flowlane.intel.register import inventories

	_can_read()
	m = _intel_map(map)
	return {"map": map, "cycle": m.intel_cycle, "company": m.intel_company, "can_write": design_api._has_write(), "rows": inventories.output_inventory(map), "requirements": _req_options(map)}


@frappe.whitelist(methods=["POST"])
def save_output(doc) -> dict:
	from flowlane.intel.register import inventories

	_can_write()
	return _save_row(inventories.OUTPUT, _values(doc), OUTPUT_WRITABLE, ("output_type", "ref_name")).as_dict()


@frappe.whitelist(methods=["POST"])
def draft_outputs(map: str) -> dict:
	from flowlane.intel.register import inventories

	_can_write()
	_intel_map(map)
	return {"created": inventories.draft_outputs(map)}


@frappe.whitelist()
def list_integrations(map: str) -> dict:
	"""§10: the register, plus (builder roles) the webhooks found on the step DocTypes as a prefill."""
	from flowlane.intel.register import inventories

	_can_read()
	m = _intel_map(map)
	builder = design_api._has_write()
	rows = frappe.get_all(inventories.INTEGRATION, filters={"process_map": map}, fields=["*"], order_by="int_id asc")
	for r in rows:
		r["warnings"] = inventories.integration_warnings(r)
		if not builder:
			for k in ("owner_user", "source_ref", "source_host"):  # builder-side only (I2, M2)
				r.pop(k, None)
	return {
		"map": map,
		"cycle": m.intel_cycle,
		"company": m.intel_company,
		"can_write": builder,
		"rows": rows,
		"found": inventories.webhook_integrations(map) if builder else [],  # webhook hosts: builder roles only (R63a)
		"requirements": _req_options(map),
	}


@frappe.whitelist(methods=["POST"])
def save_integration(doc) -> dict:
	from flowlane.intel.register import inventories

	_can_write()
	values = _values(doc)
	row = _save_row(inventories.INTEGRATION, values, INTEGRATION_WRITABLE, ("source_ref",) if not values.get("name") else ())
	return {**row.as_dict(), "warnings": inventories.integration_warnings(row)}


@frappe.whitelist()
def list_migration(map: str) -> dict:
	"""§11: the design's migration entities with their AUTO templates."""
	from flowlane.intel.catalog.onebook import design_info
	from flowlane.intel.register import inventories

	_can_read()
	m = _intel_map(map)
	builder = design_api._has_write()
	rows = frappe.get_all(inventories.ENTITY, filters={"process_map": map}, fields=["*"], order_by="sequence asc, creation asc")
	for r in rows:
		template = json.loads(r.pop("template_json") or "null")
		if builder:
			r["template"] = template
		elif template:  # read-only roles: counts only, no field names or origins (M2)
			r["template"] = {"count": len(template["columns"]), "mandatory_count": sum(1 for c in template["columns"] if c["reqd"])}
	return {"map": map, "cycle": m.intel_cycle, "company": m.intel_company, "can_write": builder, "rows": rows, "catalog": design_info(map), "requirements": _req_options(map)}


@frappe.whitelist(methods=["POST"])
def save_migration_entity(doc) -> dict:
	from flowlane.intel.register import inventories

	_can_write()
	return _save_row(inventories.ENTITY, _values(doc), ENTITY_WRITABLE, ("entity",)).as_dict()


@frappe.whitelist(methods=["POST"])
def draft_migration(map: str) -> dict:
	from flowlane.intel.register import inventories

	_can_write()
	_intel_map(map)
	return {"created": inventories.draft_migration(map)}


@frappe.whitelist()
def download_migration_template(map: str, doctype: str) -> None:
	"""A CSV header row as Data Import reads it (columns derived from the site meta): builder roles, and only for an
	entity of the design's migration plan (M3)."""
	from flowlane.intel.register import inventories

	_can_write()
	_intel_map(map)
	if not frappe.db.exists(inventories.ENTITY, {"process_map": map, "entity": doctype}):
		frappe.throw(frappe._("{0} is not in this design's migration plan").format(doctype))
	frappe.response["type"] = "download"
	frappe.response["filename"] = f"{frappe.scrub(doctype)}_template.csv"
	frappe.response["filecontent"] = inventories.template_csv(doctype)


def _req_options(map: str) -> list[dict]:
	return frappe.get_all(REQUIREMENT, filters={"process_map": map, "disposition": ["!=", "Rejected"]}, fields=["name", "req_id", "story", "disposition"], order_by="seq asc")
