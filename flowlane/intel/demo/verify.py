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
	out["signed_uat_runs"] = _signed_runs()
	out["ok"] = all(m["ok"] for c in truth["companies"] for m in out[c].values()) and out["signed_uat_runs"]["ok"]
	return out


def _signed_runs() -> dict:
	"""Every signed UAT run still hashes to its signature (R120, R125): `actual` lists the runs that do not."""
	from flowlane.intel.acceptance.uat import verify_signed_runs

	changed = verify_signed_runs()
	return {"expected": [], "actual": changed, "ok": not changed}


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
	result.update(_case_metrics(company, "P2P", truth))
	custom = truth.get("custom_code") or {}
	if truth.get("o2c"):
		result.update(_o2c(company, truth["o2c"], len(custom.get("chains") or {})))
	if custom:
		result.update(_custom_code(custom))
	if truth.get("mfg"):
		result.update(_mfg(company, truth["mfg"]))
	if truth.get("inv"):
		result.update(_inv(company, truth["inv"]))
	if truth.get("htp"):
		result.update(_htp(company, truth["htp"]))
	if truth.get("exp"):
		result.update(_exp(company, truth["exp"]))
	if truth.get("crm"):
		result.update(_crm(company, truth))
	return result


def _company_names(doctype: str, company: str) -> list:
	return frappe.get_all(doctype, filters={"company": company}, pluck="name")


def _median_days(links: list, events: dict, a: str, b: str, to_subtype: str | None = None):
	gaps = []
	for link in links:
		if (link.from_doctype, link.to_doctype) != (a, b) or (to_subtype and link.to_subtype != to_subtype):
			continue
		up = events.get((a, link.from_name), {})
		down = _created(events.get((b, link.to_name), {}))
		start = up.get("Submitted") or _created(up)
		if start and down:
			gaps.append((down - start).total_seconds() / 86400)
	return round(median(gaps), 2) if gaps else None


def _exceptions(company: str, kind: str, cycle: str = "P2P") -> list:
	"""Every live exception of one cycle for the company, unfiltered: verify checks the product's own numbers."""
	return frappe.get_all(
		"Intel Exception",
		filters={"company": company, "cycle": cycle, "exception_type": kind, "stale": 0},
		fields=["ref_doctype", "ref_name", "user", "expected", "actual"],
		limit_page_length=0,
	)


def _case_metrics(company: str, cycle: str, truth: dict, prefix: str = "") -> dict:
	"""Case and orphan counts of the cycle against truth (an orphan case is keyed by a non-anchor document)."""
	anchor = frappe.db.get_value("Intel Cycle", cycle, "anchor_doctype")
	rows = frappe.get_all("Intel Case", filters={"company": company, "cycle": cycle}, pluck="anchor_doctype", limit_page_length=0)
	return {
		f"{prefix}cases": _metric(truth["cases"], len(rows)),
		f"{prefix}orphan_cases": _metric(truth["orphans"], sum(1 for d in rows if d != anchor)),
	}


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


def _o2c(company: str, truth: dict, extra_cases: int = 0) -> dict:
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
	result.update(_case_metrics(company, "O2C", {**truth, "cases": truth["cases"] + extra_cases}, "o2c_"))
	return result


def _custom_code(truth: dict) -> dict:
	"""intel_custom_demo: every recorded Sales Order is linked to the Material Request its hook raised."""
	chains = truth["chains"]
	links = frappe.get_all(
		"Intel Doc Link",
		filters={"from_doctype": SO, "from_name": ["in", [*chains, ""]], "to_doctype": "Material Request"},
		fields=["from_name", "to_name"],
		limit_page_length=0,
	)
	return {"custom_code_so_to_mr": _metric(sorted(chains.items()), sorted((x.from_name, x.to_name) for x in links))}


def _o2c_exceptions(company: str, truth: dict) -> dict:
	"""Role: Ravi's planted Sales Orders plus the P2P-sourced Sales Orders (Neha, no lane: an O2C case too, so an unmapped
	user there as in P2P). Path: the invoices billed before delivery (the pack designs Standard + Direct SO). Approval: none planted."""
	roles = sorted({e.ref_name for e in _exceptions(company, "Role", "O2C")})
	paths = sorted({e.ref_name for e in _exceptions(company, "Path", "O2C")})
	approvals = sorted({e.ref_name for e in _exceptions(company, "Approval", "O2C")})
	return {
		"o2c_role_exceptions": _metric(sorted(set(truth["role_violation_sos"]) | set(truth["p2p_sourced_sos"])), roles),
		"o2c_path_exceptions": _metric(sorted(truth["sibf_sis"]), paths),
		"o2c_approval_exceptions": _metric([], approvals),
	}


# ------------------------------------------------------------------ manufacturing (by names, over the demo finished items)

WO, SE, MR, SR = "Work Order", "Stock Entry", "Material Request", "Stock Reconciliation"
TRANSFER_FOR_MFG, MANUFACTURE = "Material Transfer for Manufacture", "Manufacture"
LINK_FIELDS = ["from_doctype", "from_name", "to_doctype", "to_name", "from_subtype", "to_subtype"]


def _mfg(company: str, truth: dict) -> dict:
	from flowlane.intel.demo.chains_mfg import FINISHED

	wos = frappe.get_all(WO, filters={"company": company, "production_item": ["in", list(FINISHED)], "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0)
	links = frappe.get_all("Intel Doc Link", filters={"from_doctype": WO, "from_name": ["in", [*wos, ""]], "to_doctype": SE}, fields=LINK_FIELDS, limit_page_length=0)
	inbound = {x.to_name for x in frappe.get_all("Intel Doc Link", filters={"to_doctype": WO, "to_name": ["in", [*wos, ""]]}, fields=LINK_FIELDS, limit_page_length=0)}
	events = _events([WO, SE], False)
	by = lambda sub: {x.from_name for x in links if x.to_subtype == sub}  # noqa: E731
	transferred, manufactured = by(TRANSFER_FOR_MFG), by(MANUFACTURE)
	backflush = manufactured - transferred
	direct = set(wos) - inbound
	standard = transferred - direct  # a work order made from scratch is transferred and manufactured like a planned one
	total = len(wos) or 1
	pct = lambda n: round(100.0 * n / total, 1)  # noqa: E731
	mix = truth["start_mix_pct"]
	result = {
		"mfg_work_orders": _metric(truth["chains"], len(wos)),
		"mfg_start_mix_standard_pct": _metric(mix["standard"], pct(len(standard)), PCT_TOL),
		"mfg_start_mix_backflush_pct": _metric(mix["backflush"], pct(len(backflush)), PCT_TOL),
		"mfg_start_mix_direct_pct": _metric(mix["direct"], pct(len(direct)), PCT_TOL),
		"mfg_backflush_wos": _metric(sorted(truth["backflush_wos"]), sorted(backflush)),
		"mfg_direct_wos": _metric(sorted(truth["direct_wos"]), sorted(direct)),
		"mfg_wo_to_transfer_median_days": _metric(truth["median_delay_days"]["wo_to_transfer"], _median_days(links, events, WO, SE, TRANSFER_FOR_MFG), DAY_TOL),
	}
	result.update(_mfg_exceptions(company, truth))
	result.update(_case_metrics(company, "MFG", truth, "mfg_"))
	return result


def _mfg_exceptions(company: str, truth: dict) -> dict:
	"""Role: Manufacture entries submitted by Ravi (Purchase lane). Path: the pack designs Standard + Make-to-order + Direct WO in
	Trading, so even the backflushed work orders (Work Order -> Manufacture is a Standard hand-off) are no Path exceptions.
	Retail's work orders are all planned. Approval: none planted."""
	names = lambda kind: sorted({e.ref_name for e in _exceptions(company, kind, "MFG")})  # noqa: E731
	return {
		"mfg_role_exceptions": _metric(sorted(truth["role_violation_ses"]), names("Role")),
		"mfg_path_exceptions": _metric(sorted(truth["path_exception_wos"]), names("Path")),
		"mfg_approval_exceptions": _metric([], names("Approval")),
	}


# ------------------------------------------------------------------ inventory (by names, over the demo stock items)


def _inv(company: str, truth: dict) -> dict:
	from flowlane.intel.demo.chains_mfg import INV_ITEMS

	parents = set(frappe.get_all("Stock Entry Detail", filters={"item_code": ["in", list(INV_ITEMS)]}, pluck="parent", limit_page_length=0))
	moves = frappe.get_all(SE, filters={"company": company, "name": ["in", [*parents, ""]], "purpose": ["in", ["Material Transfer", "Material Issue"]], "docstatus": ["!=", 2]}, fields=["name", "purpose"], limit_page_length=0)
	recon_parents = set(frappe.get_all("Stock Reconciliation Item", filters={"item_code": ["in", list(INV_ITEMS)]}, pluck="parent", limit_page_length=0))
	recons = frappe.get_all(SR, filters={"company": company, "docstatus": ["!=", 2], "name": ["in", [*recon_parents, ""]]}, pluck="name", limit_page_length=0)
	links = frappe.get_all("Intel Doc Link", filters={"from_doctype": MR, "to_doctype": SE, "to_name": ["in", [m.name for m in moves] or [""]]}, fields=LINK_FIELDS, limit_page_length=0)
	events = _events([MR, SE], False)
	requested = {x.to_name for x in links if x.to_subtype == "Material Transfer"}
	issues = {x.to_name for x in links if x.to_subtype == "Material Issue"}
	direct = {m.name for m in moves if m.purpose == "Material Transfer"} - requested
	total = (len(moves) + len(recons)) or 1
	pct = lambda n: round(100.0 * n / total, 1)  # noqa: E731
	mix = truth["mix_pct"]
	result = {
		"inv_moves": _metric(truth["chains"], total),
		"inv_requested_transfer_pct": _metric(mix["requested"], pct(len(requested)), PCT_TOL),
		"inv_direct_transfer_pct": _metric(mix["direct"], pct(len(direct)), PCT_TOL),
		"inv_issue_pct": _metric(mix["issue"], pct(len(issues)), PCT_TOL),
		"inv_reconciliation_pct": _metric(mix["recon"], pct(len(recons)), PCT_TOL),
		"inv_requested_transfer_ses": _metric(sorted(truth["requested_transfer_ses"]), sorted(requested)),
		"inv_direct_transfer_ses": _metric(sorted(truth["direct_transfer_ses"]), sorted(direct)),
		"inv_issue_ses": _metric(sorted(truth["issue_ses"]), sorted(issues)),
		"inv_reconciliations": _metric(sorted(truth["reconciliations"]), sorted(recons)),
		"inv_request_to_entry_median_days": _metric(truth["median_delay_days"]["request_to_entry"], _median_days(links, events, MR, SE), DAY_TOL),
	}
	names = lambda kind: sorted({e.ref_name for e in _exceptions(company, kind, "INV")})  # noqa: E731
	result.update(
		{
			# Direct transfers are Path exceptions where the design lacks them (Retail); no role or approval deviation is planted
			"inv_path_exceptions": _metric(sorted(truth["path_exception_ses"]), names("Path")),
			"inv_role_exceptions": _metric([], names("Role")),
			"inv_approval_exceptions": _metric([], names("Approval")),
		}
	)
	result.update(_case_metrics(company, "INV", _with_ambient_inv(company, truth), "inv_"))
	return result


def _with_ambient_inv(company: str, truth: dict) -> dict:
	"""Truth plus the inventory cases other generators or hand-made data add (their Material Receipts, unplanted reconciliations), read live."""
	receipts = set(frappe.get_all(SE, filters={"company": company, "purpose": "Material Receipt", "docstatus": 1}, pluck="name", limit_page_length=0))
	recons = set(frappe.get_all(SR, filters={"company": company, "docstatus": 1}, pluck="name", limit_page_length=0))
	extra_receipts = receipts - set(truth["receipts"])
	extra_recons = recons - set(truth["reconciliations"]) - set(truth.get("other_reconciliations", []))
	n = len(extra_receipts) + len(extra_recons)
	return {"cases": truth["cases"] + n, "orphans": truth["orphans"] + len(extra_recons)}


# ------------------------------------------------------------------ payroll and expense (by names, over the demo employees' documents)

PAYROLL, SLIP, JE, CLAIM, ADVANCE, PAY = "Payroll Entry", "Salary Slip", "Journal Entry", "Expense Claim", "Employee Advance", "Payment Entry"


def _links_from(doctype: str, names: list, to_doctype: str) -> list:
	return frappe.get_all("Intel Doc Link", filters={"from_doctype": doctype, "from_name": ["in", [*names, ""]], "to_doctype": to_doctype}, fields=LINK_FIELDS, limit_page_length=0)


def _htp(company: str, truth: dict) -> dict:
	"""Payroll runs -> slips (header link) and -> accrual / bank journals (journal references), by names."""
	runs = truth["payroll_entries"]
	slips = _links_from(PAYROLL, runs, SLIP)
	journals = _links_from(PAYROLL, runs, JE)
	by_type = lambda sub: sorted({x.to_name for x in journals if x.to_subtype == sub})  # noqa: E731
	payrolled = {x.to_name for x in slips}
	all_slips = set(frappe.get_all(SLIP, filters={"company": company, "docstatus": 1, "employee": ["in", _demo_employees(company)]}, pluck="name", limit_page_length=0))
	events = _events([PAYROLL, JE], False)
	names = lambda kind: sorted({e.ref_name for e in _exceptions(company, kind, "HTP")})  # noqa: E731
	result = {
		"htp_payroll_entries": _metric(len(runs), len(frappe.get_all(PAYROLL, filters={"name": ["in", runs], "docstatus": 1}, pluck="name"))),
		"htp_payroll_slips": _metric(truth["slips"], len(payrolled)),
		"htp_accrual_entries": _metric(truth["accrual_entries"], by_type("Journal Entry")),
		"htp_bank_entries": _metric(truth["bank_entries"], by_type("Bank Entry")),
		"htp_direct_slips": _metric(truth["direct_slips"], sorted(all_slips - payrolled)),
		"htp_payroll_to_bank_median_days": _metric(truth["median_delay_days"]["payroll_to_bank"], _median_days(journals, events, PAYROLL, JE, "Bank Entry"), DAY_TOL),
		# Role: bank entries made by Hema (HR); Path: direct slips where the design lacks them; Approval: no workflow on payroll
		"htp_role_exceptions": _metric(truth["role_violation_jes"], names("Role")),
		"htp_path_exceptions": _metric(truth["path_exception_slips"], names("Path")),
		"htp_approval_exceptions": _metric([], names("Approval")),
	}
	result.update(_case_metrics(company, "HTP", truth, "htp_"))
	return result


def _demo_employees(company: str) -> list:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	return frappe.get_all("Employee", filters={"company": company, "first_name": ["like", f"Intel {abbr} Staff %"]}, pluck="name") or [""]


def _exp(company: str, truth: dict) -> dict:
	"""Claims -> employee payments / bank journals, advances -> payments and claims, by names."""
	claims = frappe.get_all(CLAIM, filters={"company": company, "docstatus": 1, "employee": ["in", _demo_employees(company)]}, pluck="name", limit_page_length=0)
	advances = frappe.get_all(ADVANCE, filters={"company": company, "docstatus": 1, "employee": ["in", _demo_employees(company)]}, pluck="name", limit_page_length=0)
	paid = {x.from_name for x in _links_from(CLAIM, claims, PAY)}
	journal = _links_from(CLAIM, claims, JE)
	settled = {x.to_name for x in _links_from(ADVANCE, advances, CLAIM)}
	advance_paid = {x.from_name for x in _links_from(ADVANCE, advances, PAY)}
	total = len(claims) or 1
	pct = lambda n: round(100.0 * n / total, 1)  # noqa: E731
	mix = truth["mix_pct"]
	names = lambda kind: sorted({e.ref_name for e in _exceptions(company, kind, "EXP")})  # noqa: E731
	result = {
		"exp_claims": _metric(truth["chains"], len(claims)),
		"exp_claim_payment_pct": _metric(mix["claim"], pct(len(paid)), PCT_TOL),
		"exp_advance_pct": _metric(mix["advance"], pct(len(settled)), PCT_TOL),
		"exp_journal_pct": _metric(mix["journal"], pct(len({x.from_name for x in journal})), PCT_TOL),
		"exp_pe_claims": _metric(truth["pe_claims"], sorted(paid)),
		"exp_advance_claims": _metric(truth["advance_claims"], sorted(settled)),
		"exp_paid_advances": _metric(truth["advances"], sorted(advance_paid)),
		"exp_journal_jes": _metric(truth["journal_jes"], sorted({x.to_name for x in journal if x.to_subtype == "Bank Entry"})),
		# Approval: claims submitted without the workflow's Approved state; Path: claims paid by journal where not designed
		"exp_approval_exceptions": _metric(truth["approval_bypass_claims"], names("Approval")),
		"exp_path_exceptions": _metric(truth["path_exception_jes"], names("Path")),
		"exp_role_exceptions": _metric([], names("Role")),
	}
	result.update(_case_metrics(company, "EXP", truth, "exp_"))
	return result


def _crm(company: str, truth: dict) -> dict:
	"""Lead conversions, quotation hand-offs, time in Proposal and LEAD / DEAL exceptions, by names (Frappe CRM)."""
	from flowlane.intel import status
	from flowlane.intel.demo import chains_crm as cc

	crm = truth["crm"]
	abbr = frappe.get_cached_value("Company", company, "abbr")
	deals = cc.demo_names("CRM Deal", abbr)
	converted = {x.from_name for x in _company_links("CRM Lead", "CRM Deal", company)}
	born = {x.to_name for x in _company_links("CRM Lead", "CRM Deal", company)}
	quotes = {x.to_name for x in _company_links("CRM Deal", QT, company)}
	days = []
	for visits in status.walks("CRM Deal", deals).values():
		days += [(b.ts - a.ts).total_seconds() / 86400 for a, b in status.moves(visits) if a.status == "Proposal/Quotation"]
	names = lambda kind, cycle: sorted({e.ref_name for e in _exceptions(company, kind, cycle)})  # noqa: E731
	result = {
		"crm_converted_leads": _metric(crm["converted_leads"], sorted(converted)),
		"crm_direct_deals": _metric(crm["direct_deals"], sorted(set(deals) - born)),
		"crm_quotations": _metric(crm["quotations"], sorted(quotes)),
		"crm_proposal_median_days": _metric(crm["proposal_median_days"], round(median(days), 2) if days else None, DAY_TOL),
		"lead_path_exceptions": _metric(truth["lead"]["path_exception_leads"], names("Path", "LEAD")),
		"lead_role_exceptions": _metric(truth["lead"]["role_exception_leads"], names("Role", "LEAD")),
		"deal_path_exceptions": _metric(truth["deal"]["path_exception_deals"], names("Path", "DEAL")),
		"deal_role_exceptions": _metric(truth["deal"]["role_exception_deals"], names("Role", "DEAL")),
		"crm_approval_exceptions": _metric([], names("Approval", "LEAD") + names("Approval", "DEAL")),
	}
	result.update(_case_metrics(company, "LEAD", truth["lead"], "lead_"))
	result.update(_case_metrics(company, "DEAL", truth["deal"], "deal_"))
	return result


def _company_links(from_doctype: str, to_doctype: str, company: str) -> list:
	return frappe.get_all(
		"Intel Doc Link", filters={"from_doctype": from_doctype, "to_doctype": to_doctype, "company": company}, fields=["from_name", "to_name"], limit_page_length=0
	)
