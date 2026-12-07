"""Document sections 12 (acceptance tests), 13 (UAT entry / exit and result) and 15 (traceability) — Plan 12 Task 5.
Registered in `register.sections.BUILDERS`; `register.document` imports this module."""

import json

import frappe

from flowlane.intel.register.sections import builder

TEST = "Intel Acceptance Test"
RUN = "Intel UAT Run"


@builder("tests")
def _tests(ctx) -> dict:
	"""§12: the signed tests of the B in view (live: the Ready tests a B would sign); the builder view adds drafts."""
	if ctx.view == "builder":
		rows = frappe.get_all(TEST, filters={"process_map": ctx.map, "status": ["!=", "Retired"]}, fields=["test_id", "kind", "title", "scenario", "test_data", "negative", "requirement", "gap", "std_test", "step_code", "status"], order_by="test_id asc")
		gap_ids = dict(frappe.get_all("Intel Gap", filters={"name": ["in", [r.gap for r in rows if r.gap] or [""]]}, fields=["name", "gap_id"], as_list=True))
		tests = [{**_test(r, r.requirement, gap_ids.get(r.gap), r.std_test), "status": r.status} for r in rows]
		return {"tests": tests, "counts": _counts(tests)}
	snap = ctx.b_snap
	if not snap:
		return {"tests": [], "note": "Stage B (requirements and tests) is not signed yet for this version."}
	if "tests" not in snap:
		return {"tests": [], "note": "This version was signed before acceptance tests were part of the pack."}
	tests = [_test(t, t.get("req_id"), t.get("gap_id"), t.get("std_id")) for t in sorted(snap["tests"], key=lambda t: t["test_id"])]
	return {"tests": tests, "counts": _counts(tests)}


def _test(t, req_id, gap_id, std_id) -> dict:
	return {
		"test_id": t.get("test_id"),
		"kind": t.get("kind"),
		"title": t.get("title"),
		"lines": (t.get("scenario") or "").splitlines(),
		"test_data": t.get("test_data"),
		"negative": bool(t.get("negative")),
		"req_id": req_id,
		"gap_id": gap_id,
		"std_id": std_id,
		"step_code": t.get("step_code"),
	}


def _counts(tests: list[dict]) -> dict:
	out = {"total": len(tests), "negative": sum(1 for t in tests if t["negative"])}
	for t in tests:
		out[t["kind"]] = out.get(t["kind"], 0) + 1
	return out


@builder("uat")
def _uat(ctx) -> dict:
	"""§13: the latest UAT run of the B in view (live: the latest run): criteria, results and the signature."""
	from flowlane.intel.acceptance import uat

	filters = {"process_map": ctx.map, "status": ["!=", "Abandoned"]}
	if not ctx.live and ctx.pack_b:
		filters["b_pack"] = ctx.pack_b["name"]
	name = frappe.db.get_value(RUN, filters, "name", order_by="creation desc")
	if not name:
		return {"run": None, "note": "No UAT run yet for this version."}
	doc = frappe.get_doc(RUN, name)
	results = [r.as_dict() for r in doc.results]
	exits = uat.exit_by_key(results) if results and doc.status != "Signed" else {}
	criteria = []
	for c in doc.criteria:
		met, detail = bool(c.met), c.evidence
		if c.auto_key in exits:
			met, detail = not exits[c.auto_key], "; ".join(exits[c.auto_key]) or "Met"
		if ctx.view != "builder" and c.kind == "Entry" and c.auto_key:
			detail = None  # the client view shows whether an entry criterion held, not the builder's evidence
		criteria.append({"kind": c.kind, "text": c.text, "met": met, "detail": detail, "auto": bool(c.auto_key)})
	counts = {k: 0 for k in uat.RESULTS}
	for r in results:
		counts[r["result"] or "Not run"] += 1
	name_of = lambda u: frappe.db.get_value("User", u, "full_name") or u if u else None  # noqa: E731
	return {
		"run": {
			"run_id": doc.run_id,
			"title": doc.title,
			"status": doc.status,
			"environment": doc.environment,
			"window": [str(doc.window_from) if doc.window_from else None, str(doc.window_to) if doc.window_to else None],
			"business_owner": name_of(doc.business_owner),
		},
		"criteria": criteria,
		"counts": counts,
		"results": [{"test_id": r["test_id"], "result": r["result"], "tester": name_of(r["tester"]), "tested_on": str(r["tested_on"]) if r["tested_on"] else None, "defect_ref": r["defect_ref"], "defect_severity": r["defect_severity"], "defect_open": bool(r["defect_open"]), "exception_note": r["exception_note"], "exception_by": name_of(r.get("exception_by"))} for r in results],
		"signed": {"by": name_of(doc.business_owner), "on": str(doc.signed_on), "results_hash": doc.results_hash, "intact": uat.intact(doc)} if doc.status == "Signed" else None,
	}


@builder("trace")
def _trace(ctx) -> dict | None:
	"""§15: the traceability rows and the build-completeness findings (builder and audit views only, always live)."""
	if ctx.view not in ("builder", "audit"):
		return None
	from flowlane.intel.acceptance import completeness, trace

	return {"rows": trace.trace_rows(ctx.map), **completeness.summary(completeness.check(completeness.collect(ctx.map)))}
