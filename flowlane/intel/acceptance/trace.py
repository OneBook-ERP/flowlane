"""Traceability (standard §3 section 15, §5; Plan 12 Task 5): step → requirement → gap element → build artefact →
test → result → sign-off, one row per (requirement, element, test). Steps without a requirement keep a row
("Standard, no requirement"), with their standard tests."""

import csv
import io
import json

import frappe

from flowlane.intel.acceptance import artefacts
from flowlane.intel.acceptance.tests import TEST
from flowlane.intel.register.requirement import GAP, REQUIREMENT

PACK = "Intel Signed Pack"
COLUMNS = ("step_code", "step_name", "req_id", "moscow", "disposition", "gap_id", "fix_type", "tier", "approval_status", "artefacts", "test_ids", "result", "run_id", "tested_on", "a_version", "b_version", "uat_run", "note")
NO_REQUIREMENT = "Standard, no requirement"


def trace_rows(map: str) -> list[dict]:
	steps = frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["name", "step_id", "step_name", "intel_step_code"], order_by="intel_step_code asc, sequence asc")
	reqs = frappe.get_all(REQUIREMENT, filters={"process_map": map}, fields=["name", "req_id", "map_step", "moscow", "disposition"], order_by="seq asc")
	elements = frappe.get_all(GAP, filters={"process_map": map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"]}, fields=["name", "gap_id", "requirement", "fix_type", "tier", "approval_status"], order_by="gap_id asc")
	tests = frappe.get_all(TEST, filters={"process_map": map, "status": ["!=", "Retired"]}, fields=["test_id", "kind", "requirement", "gap", "step_code"], order_by="test_id asc")
	arts: dict = {}
	for a in frappe.get_all(artefacts.ARTEFACT, filters={"process_map": map}, fields=["gap", "artefact_type", "ref_name", "found_by"], order_by="artefact_type asc, ref_name asc"):
		arts.setdefault(a.gap, []).append(f"{a.artefact_type}: {a.ref_name}" + (" (tag)" if a.found_by == "Tag" else ""))
	results, uat_signed = _results(map)
	a_version, b_versions = _signed_versions(map)

	def row(step, req=None, el=None, test=None, note=None):
		res = results.get(test["test_id"]) if test else None
		return {
			"step_code": step.intel_step_code if step else None,
			"step_name": step.step_name if step else "Whole process",
			"req_id": req.req_id if req else None,
			"moscow": req.moscow if req else None,
			"disposition": req.disposition if req else None,
			"gap_id": el.gap_id if el else None,
			"fix_type": el.fix_type if el else None,
			"tier": el.tier if el else None,
			"approval_status": el.approval_status if el else None,
			"artefacts": arts.get(el.name, []) if el else [],
			"test_ids": [test["test_id"]] if test else [],
			"latest_result": res,
			"signed": {"a_version": a_version, "b_version": _b_version(b_versions, req, test), "uat_run": uat_signed.get(test["test_id"]) if test else None},
			"note": note,
		}

	out = []
	by_step = {s.name: s for s in steps}
	codes = {s.intel_step_code for s in steps if s.intel_step_code}
	groups: dict = {}
	for r in reqs:
		groups.setdefault(r.map_step if r.map_step in by_step else None, []).append(r)
	for step in [*steps, None]:
		mine = groups.get(step.name if step else None, [])
		std = [t for t in tests if t.kind == "Standard" and ((step.intel_step_code and t.step_code == step.intel_step_code) if step else t.step_code not in codes)]
		if step and not mine:
			out += [row(step, test=t, note=NO_REQUIREMENT) for t in std] or [row(step, note=NO_REQUIREMENT)]
			continue
		out += [row(step, test=t) for t in std]
		for req in mine:
			start = len(out)
			for el in [e for e in elements if e.requirement == req.name]:
				out += [row(step, req, el, t) for t in tests if t.gap == el.name] or [row(step, req, el)]
			out += [row(step, req, test=t) for t in tests if t.requirement == req.name and not t.gap]
			if len(out) == start:
				out.append(row(step, req))
	return out


def _b_version(b_versions: list, req, test) -> str | None:
	"""The latest B that signed this row: by its test where the B carries tests (schema 4), else by its requirement."""
	for version, req_ids, test_ids in b_versions:
		if test_ids is not None and test:
			if test["test_id"] in test_ids:
				return version
		elif req and req.req_id in req_ids:
			return version
	return None


def _results(map: str) -> tuple[dict, dict]:
	"""test_id -> latest result of the latest non-abandoned run; test_id -> run_id of the latest signed run with it."""
	runs = frappe.get_all("Intel UAT Run", filters={"process_map": map, "status": ["!=", "Abandoned"]}, fields=["name", "run_id", "status"], order_by="creation desc")
	latest, signed = {}, {}
	for i, run in enumerate(runs):
		rows = frappe.get_all("Intel UAT Result", filters={"parent": run.name, "parenttype": "Intel UAT Run"}, fields=["test_id", "result", "tested_on"])
		for r in rows:
			if i == 0:
				latest[r.test_id] = {"run_id": run.run_id, "result": r.result, "tested_on": str(r.tested_on) if r.tested_on else None}
			if run.status == "Signed":
				signed.setdefault(r.test_id, run.run_id)
	return latest, signed


def _signed_versions(map: str) -> tuple[str | None, list]:
	a = frappe.db.get_value(PACK, {"process_map": map, "status": "Signed", "stage": ["in", ["A", "Full"]]}, "version", order_by="effective_from desc, creation desc")
	bs = []
	for p in frappe.get_all(PACK, filters={"process_map": map, "status": ["in", ["Signed", "Superseded"]], "stage": "B"}, fields=["version", "snapshot"], order_by="effective_from desc, creation desc"):
		snap = json.loads(p.snapshot or "{}")
		tests = {t["test_id"] for t in snap["tests"]} if "tests" in snap else None
		bs.append((p.version, {r["req_id"] for r in snap.get("requirements", [])}, tests))
	return a, bs


def _cell(value) -> str:
	"""Free text never runs as a spreadsheet formula: a leading = + - @ (or tab / CR) gets a quote."""
	if value is None:
		return ""
	text = str(value)
	return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(rows: list[dict]) -> str:
	buf = io.StringIO()
	w = csv.writer(buf)
	w.writerow(COLUMNS)
	for r in rows:
		res, signed = r.get("latest_result") or {}, r.get("signed") or {}
		flat = {
			**r,
			"artefacts": "; ".join(r.get("artefacts") or []),
			"test_ids": "; ".join(r.get("test_ids") or []),
			"result": res.get("result"),
			"run_id": res.get("run_id"),
			"tested_on": res.get("tested_on"),
			"a_version": signed.get("a_version"),
			"b_version": signed.get("b_version"),
			"uat_run": signed.get("uat_run"),
		}
		w.writerow([_cell(flat.get(c)) for c in COLUMNS])
	return buf.getvalue()
