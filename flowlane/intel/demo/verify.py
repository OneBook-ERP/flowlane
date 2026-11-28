"""Compare mined numbers (Doc Links, Events, Exceptions) with the demo ground truth."""

import json
from statistics import median

import frappe

from flowlane.intel.govern.stats import _created, _events

PO, PI, PR = "Purchase Order", "Purchase Invoice", "Purchase Receipt"
SO, DN, SI, QT = "Sales Order", "Delivery Note", "Sales Invoice", "Quotation"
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
	if truth.get("o2c"):
		result.update(_o2c(company, truth["o2c"]))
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


def _exceptions(company: str, kind: str, cycle: str = "P2P") -> list:
	"""Live exceptions of one cycle on that cycle's own documents.

	Sales Order, Payment Entry and similar doctypes are members of both cycles, so each cycle's cases also contain the other
	cycle's documents (a customer Payment Entry is an unexplained `(new)` Payment Entry to P2P). Those are scoped out by name.
	"""
	rows = frappe.get_all(
		"Intel Exception",
		filters={"company": company, "cycle": cycle, "exception_type": kind, "stale": 0},
		fields=["ref_doctype", "ref_name", "user", "expected", "actual"],
		limit_page_length=0,
	)
	foreign = _o2c_names(company)
	if cycle == "P2P":
		return [e for e in rows if e.ref_name not in foreign]
	return [e for e in rows if e.ref_name in foreign or (kind == "Role" and e.ref_doctype == SO)]


def _o2c_names(company: str) -> set:
	"""Names of every document the O2C generator made for the company (customer-side Payment Entries included)."""
	from flowlane.intel.demo.masters import O2C_CUSTOMER

	names = set()
	for doctype in (SO, DN, SI):
		names |= set(frappe.get_all(doctype, filters={"company": company, "customer": O2C_CUSTOMER}, pluck="name", limit_page_length=0))
	names |= set(frappe.get_all("Payment Entry", filters={"company": company, "party": O2C_CUSTOMER}, pluck="name", limit_page_length=0))
	names |= set(frappe.get_all(QT, filters={"company": company, "party_name": O2C_CUSTOMER}, pluck="name", limit_page_length=0))
	return names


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


# ------------------------------------------------------------------ order to cash (by names, over the O2C demo customer's documents)


def _o2c(company: str, truth: dict) -> dict:
	from flowlane.intel.demo.masters import O2C_CUSTOMER

	sos = frappe.get_all(SO, filters={"company": company, "customer": O2C_CUSTOMER, "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0)
	sis = frappe.get_all(SI, filters={"company": company, "customer": O2C_CUSTOMER, "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0)
	dns = frappe.get_all(DN, filters={"company": company, "customer": O2C_CUSTOMER, "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0)
	links = frappe.get_all("Intel Doc Link", filters={"to_name": ["in", [*sos, *sis, *dns, ""]]}, fields=["from_doctype", "from_name", "to_doctype", "to_name"], limit_page_length=0)
	pe_from = frappe.get_all("Intel Doc Link", filters={"from_name": ["in", [*sis, ""]], "to_doctype": "Payment Entry"}, fields=["from_name"], limit_page_length=0)
	events = _events([SO, DN, SI, QT], False)
	total = len(sos) or 1
	pct = lambda n: round(100.0 * n / total, 1)  # noqa: E731
	into = lambda src, dst: {x.to_name for x in links if (x.from_doctype, x.to_doctype) == (src, dst)}  # noqa: E731
	from_quotation, billed_first = into(QT, SO), into(SO, SI)
	returned = {x.from_name for x in links if (x.from_doctype, x.to_doctype) == (DN, DN)}
	mix = truth["start_mix_pct"]
	delays = truth["median_delay_days"]
	result = {
		"o2c_start_mix_quotation_pct": _metric(mix["Quotation->SO"], pct(len(from_quotation)), PCT_TOL),
		"o2c_start_mix_direct_pct": _metric(mix["direct SO"], pct(len(set(sos) - from_quotation)), PCT_TOL),
		"o2c_invoice_before_delivery_pct": _metric(truth["sibf_pct"], pct(len(billed_first)), PCT_TOL),
		"o2c_return_pct": _metric(truth["return_pct"], pct(len(returned)), PCT_TOL),
		"o2c_paid_si_pct": _metric(truth["paid_si_pct"], round(100.0 * len({x.from_name for x in pe_from}) / total, 1), PCT_TOL),
		"o2c_so_to_dn_median_days": _metric(delays["so_to_dn"], _median_days(links, events, SO, DN), DAY_TOL),
		"o2c_direct_sos": _metric(sorted(truth["direct_sos"]), sorted(set(sos) - from_quotation)),
		"o2c_invoice_before_delivery_sis": _metric(sorted(truth["sibf_sis"]), sorted(billed_first)),
	}
	result.update(_o2c_exceptions(company, truth))
	return result


def _o2c_exceptions(company: str, truth: dict) -> dict:
	"""Role exceptions: Ravi's planted Sales Orders plus the P2P-sourced Sales Orders (Neha, unmapped); Path: invoices billed before delivery."""
	roles = sorted({e.ref_name for e in _exceptions(company, "Role", "O2C")})
	paths = sorted({e.ref_name for e in _exceptions(company, "Path", "O2C")})
	approvals = sorted({e.ref_name for e in _exceptions(company, "Approval", "O2C")})
	return {
		"o2c_role_exceptions": _metric(sorted(set(truth["role_violation_sos"]) | set(truth["p2p_sourced_sos"])), roles),
		"o2c_path_exceptions": _metric(sorted(truth["sibf_sis"]), paths),
		"o2c_approval_exceptions": _metric([], approvals),
	}
