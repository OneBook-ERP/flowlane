"""Compare mined numbers (Doc Links, Events, Exceptions) with the demo ground truth."""

import json
from statistics import median

import frappe

from flowlane.intel.govern.stats import _created, _events

PO, PI, PR = "Purchase Order", "Purchase Invoice", "Purchase Receipt"
PCT_TOL, DAY_TOL = 2.0, 1.0


def verify(path: str | None = None) -> dict:
	"""{company: {metric: {expected, actual, ok}}, ...} plus top-level `ok`."""
	truth = _load(path)
	out = {c: _company(c, t) for c, t in truth["companies"].items()}
	out["ok"] = all(m["ok"] for c in truth["companies"] for m in out[c].values())
	return out


def _load(path):
	from flowlane.intel.demo.ground_truth import path as default_path

	with open(path or default_path()) as f:
		return json.load(f)


def _metric(expected, actual, tol=None) -> dict:
	ok = expected == actual if tol is None else (expected is not None and actual is not None and abs(expected - actual) <= tol)
	return {"expected": expected, "actual": actual, "ok": bool(ok)}


def _company(company: str, truth: dict) -> dict:
	pos = frappe.get_all(PO, filters={"company": company, "docstatus": ["!=", 2]}, pluck="name")
	links = frappe.get_all("Intel Doc Link", filters={"company": company}, fields=["from_doctype", "from_name", "to_doctype", "to_name"], limit_page_length=0)
	events = _events([PO, PR, PI], False)
	total = len(pos) or 1
	pct = lambda n: round(100.0 * n / total, 1)  # noqa: E731
	into_po = lambda src: {link.to_name for link in links if link.to_doctype == PO and link.from_doctype == src}  # noqa: E731
	mr, so = into_po("Material Request"), into_po("Sales Order")
	direct = [p for p in pos if p not in mr and p not in so]
	skipped = {link.from_name for link in links if link.from_doctype == PO and link.to_doctype == PI}
	amended = sum(1 for name in _company_names(PI, company) if "Amended" in events.get((PI, name), {}))
	mix = truth["start_mix_pct"]
	result = {
		"start_mix_mr_pct": _metric(mix["MR->PO"], pct(len(mr)), PCT_TOL),
		"start_mix_so_pct": _metric(mix["SO->PO"], pct(len(so)), PCT_TOL),
		"start_mix_direct_pct": _metric(mix["direct PO"], pct(len(direct)), PCT_TOL),
		"skip_pr_pct": _metric(truth["skip_pr_pct"], pct(len(skipped)), PCT_TOL),
		"rework_pct": _metric(truth["rework_pct"], pct(amended), PCT_TOL),
		"po_to_pr_median_days": _metric(truth["median_delay_days"]["po_to_pr"], _median_days(links, events, PO, PR), DAY_TOL),
	}
	result["direct_pos"] = _metric(sorted(truth.get("direct_pos", [])), sorted(direct))
	result.update(_exception_metrics(company, truth))
	return result


def _company_names(doctype: str, company: str) -> list:
	return frappe.get_all(doctype, filters={"company": company}, pluck="name")


def _median_days(links: list, events: dict, a: str, b: str):
	gaps = []
	for link in links:
		if (link.from_doctype, link.to_doctype) != (a, b):
			continue
		up = events.get((a, link.from_name), {})
		down = _created(events.get((b, link.to_name), {}))
		start = up.get("Submitted") or _created(up)
		if start and down:
			gaps.append((down - start).total_seconds() / 86400)
	return round(median(gaps), 2) if gaps else None


def _exceptions(company: str, kind: str) -> list:
	return frappe.get_all(
		"Intel Exception",
		filters={"company": company, "exception_type": kind, "stale": 0},
		fields=["ref_doctype", "ref_name", "user", "expected", "actual"],
		limit_page_length=0,
	)


def _exception_metrics(company: str, truth: dict) -> dict:
	"""Exceptions are compared by document name with what the generator recorded, never with what the miner itself found."""
	roles = {e.ref_name for e in _exceptions(company, "Role")}
	approvals = {e.ref_name for e in _exceptions(company, "Approval")}
	paths = {e.ref_name for e in _exceptions(company, "Path")}
	return {
		"role_exceptions": _metric(sorted(set(truth["role_violation_pos"]) | set(truth.get("unmapped_user_docs", []))), sorted(roles)),
		"approval_exceptions": _metric(sorted(truth["approval_bypass_pos"]), sorted(approvals)),
		"path_exceptions": _metric(sorted(truth.get("direct_pos", [])), sorted(paths)),
	}
