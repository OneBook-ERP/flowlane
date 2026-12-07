"""Build completeness (standard §5 automatic checks; Plan 12 Task 5, R111–R112).

`collect(map)` reads the model once; `check(model)` is pure. An orphan customisation — a Configured / Custom item of a
design step that no build artefact covers — is reported as *Undocumented*, severity info: on a takeover project it may
be undocumented work or scope creep, never a fault (standard §8).
"""

import json
from typing import NamedTuple

import frappe

from flowlane.intel.acceptance import artefacts
from flowlane.intel.acceptance.tests import TEST
from flowlane.intel.register.requirement import GAP, REQUIREMENT

BLOCKER, INFO = "blocker", "info"
CODES = ("MUST_WITHOUT_TEST", "GAP_WITHOUT_TEST", "GAP_WITHOUT_ARTEFACT", "UNDOCUMENTED_CUSTOMISATION", "TEST_WITHOUT_RESULT", "T3_WITHOUT_APPROVAL")
LABELS = {
	"MUST_WITHOUT_TEST": "Must requirement without a test",
	"GAP_WITHOUT_TEST": "Gap element without a test",
	"GAP_WITHOUT_ARTEFACT": "Gap element without a build artefact",
	"UNDOCUMENTED_CUSTOMISATION": "Undocumented",
	"TEST_WITHOUT_RESULT": "Ready test without a UAT result",
	"T3_WITHOUT_APPROVAL": "Custom code (T3) without senior approval",
}
NOTHING_TO_BUILD = ("S0", "S1", "P1")  # standard as is, a standard setting, a process change: no build artefact
STAGE_B_CODES = ("MUST_WITHOUT_TEST", "GAP_WITHOUT_TEST")


class Finding(NamedTuple):
	code: str
	ref: str
	message: str
	severity: str


def collect(map: str, customisations: bool = True) -> dict:
	reqs = frappe.get_all(REQUIREMENT, filters={"process_map": map}, fields=["name", "req_id", "moscow", "disposition"], order_by="seq asc")
	elements = frappe.get_all(
		GAP,
		filters={"process_map": map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"]},
		fields=["name", "gap_id", "requirement", "fix_type", "tier", "approval_status", "status"],
		order_by="gap_id asc",
	)
	tests = frappe.get_all(TEST, filters={"process_map": map, "status": ["!=", "Retired"]}, fields=["test_id", "requirement", "gap", "status", "kind"], order_by="test_id asc")
	model = {
		"requirements": [dict(r) for r in reqs],
		"elements": [dict(e) for e in elements],
		"artefacts": [dict(a) for a in frappe.get_all(artefacts.ARTEFACT, filters={"process_map": map}, fields=["gap", "ref_doctype", "ref_name"])],
		"tests": [dict(t) for t in tests],
		"latest_run": latest_run(map),
		"records": [],
	}
	if customisations:
		model["records"] = [{**r, "refs": sorted(r["refs"])} for r in artefacts.records(artefacts.design_customisations(map))]
	return model


def latest_run(map: str) -> dict | None:
	name = frappe.db.get_value("Intel UAT Run", {"process_map": map, "status": ["!=", "Abandoned"]}, "name", order_by="creation desc")
	if not name:
		return None
	doc = frappe.get_doc("Intel UAT Run", name)
	return {"run_id": doc.run_id, "status": doc.status, "results": [{"test_id": r.test_id, "result": r.result, "tested_on": str(r.tested_on) if r.tested_on else None} for r in doc.results]}


def check(model: dict) -> list[Finding]:
	out = []
	ready = [t for t in model["tests"] if t["status"] == "Ready"]
	tested_reqs = {t["requirement"] for t in ready if t.get("requirement")}
	tested_gaps = {t["gap"] for t in ready if t.get("gap")}
	built = {a["gap"] for a in model["artefacts"]}
	for r in model["requirements"]:
		if r["moscow"] == "Must" and r["disposition"] not in ("Rejected", "Parked") and r["name"] not in tested_reqs:
			out.append(Finding("MUST_WITHOUT_TEST", r["req_id"], f"{r['req_id']} is Must and has no Ready acceptance test", BLOCKER))
	for e in model["elements"]:
		if e["name"] not in tested_gaps:
			out.append(Finding("GAP_WITHOUT_TEST", e["gap_id"], f"{e['gap_id']} has no Ready acceptance test", BLOCKER))
		if e["name"] not in built and e.get("fix_type") not in NOTHING_TO_BUILD:
			out.append(Finding("GAP_WITHOUT_ARTEFACT", e["gap_id"], f"{e['gap_id']} has no build artefact tagged or linked", BLOCKER))
		if e.get("tier") == "T3" and e.get("approval_status") != "Approved":
			out.append(Finding("T3_WITHOUT_APPROVAL", e["gap_id"], f"{e['gap_id']} is custom code (T3) without senior approval", BLOCKER))
	covered = {(a["ref_doctype"], a["ref_name"]) for a in model["artefacts"]}
	for rec in model["records"]:
		if not {tuple(r) for r in rec["refs"]} & covered:
			ref = f"{rec['ref'][0]} {rec['ref'][1]}" if rec["ref"][0] != artefacts.CODE else rec["ref"][1]
			out.append(Finding("UNDOCUMENTED_CUSTOMISATION", ref, f"Undocumented: {rec['kind']} {rec['label']} ({ref})", INFO))
	run = model.get("latest_run")
	if run:
		rows = {r["test_id"]: r for r in run.get("results", [])}
		for r in rows.values():
			if (r.get("result") or "Not run") == "Not run":
				out.append(Finding("TEST_WITHOUT_RESULT", r["test_id"], f"{r['test_id']} has no result in {run['run_id']}", BLOCKER))
		for t in ready:  # a Ready test added (or made Ready) after the run started (R118)
			if t["test_id"] not in rows and (run.get("status") != "Planned"):
				out.append(Finding("TEST_WITHOUT_RESULT", t["test_id"], f"{t['test_id']} is not in {run['run_id']}", BLOCKER))
	return out


def stage_b_findings(map: str) -> list[str]:
	return [f.message for f in check(collect(map, customisations=False)) if f.code in STAGE_B_CODES]


def summary(findings: list[Finding]) -> dict:
	counts = {code: 0 for code in CODES}
	for f in findings:
		counts[f.code] += 1
	return {"counts": counts, "labels": LABELS, "findings": [f._asdict() for f in findings]}


def as_json(findings: list[Finding]) -> str:
	return json.dumps([f._asdict() for f in findings])
