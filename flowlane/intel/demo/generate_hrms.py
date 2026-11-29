"""Payroll (HTP) and expense (EXP) demo history: planted chains plus their ground truth.

Called from `generate.run` for the HTP and EXP cycles (needs the hrms app). Same conventions as the other generators:
HRMS builders (chains_hrms), back-dated documents, Intel Events written at planted timestamps, one idempotence marker
per company and cycle, truth computed from what was actually created.

Users: Hema (HR lane) runs payroll, Kiran (Employee lane) files claims and advances, Asha (Expense Approver lane)
approves them through the "Intel Expense Approval" workflow, Meena (Accounts) pays. The accrual journal is booked by
HRMS itself when the slips are submitted: its events are recorded as Administrator (a system step, ignored by role
checks), so only bank entries carry an Accounts-lane expectation.
"""

import random
from datetime import datetime, timedelta

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import add_days, add_months, date_diff, get_first_day, get_last_day, getdate, today

from flowlane.intel.demo import chains_hrms as ch
from flowlane.intel.demo import ground_truth
from flowlane.intel.demo.generate import Ctx, _commit, _delay, _quota

HTP_MARKER = "flowlane_intel_demo_htp_{}"
EXP_MARKER = "flowlane_intel_demo_exp_{}"
ASSIGNED_FROM = "2026-05-01"  # before the window: the assignments are unmeasured orphan cases, never checked

# `direct_slips`: employees paid by a hand-made slip in one month instead of the payroll run (Path where not designed);
# `hr_bank_entries`: payroll bank entries made and submitted by Hema (HR lane) instead of Accounts (Role).
TRADING_HTP = {"direct_slips": 2, "hr_bank_entries": 0, "delays": {"payroll_to_bank": 2}}
RETAIL_HTP = {"direct_slips": 0, "hr_bank_entries": 3, "delays": {"payroll_to_bank": 2}}
TRADING_HTP_VARIANTS = ["Standard payroll", "Additional salary", "Manual bank payment"]
RETAIL_HTP_VARIANTS = ["Standard payroll", "Direct salary slip"]

# `kinds`: claim -> PE, advance -> PE -> claim, claim -> bank journal. `bypass`: claims paid without reaching Approved.
EXP_KINDS = {"claim": 70, "advance": 20, "journal": 10}
TRADING_EXP = {"kinds": EXP_KINDS, "bypass": 4, "delays": {"claim_to_approval": 1, "approval_to_payment": 4, "advance_to_claim": 10}}
RETAIL_EXP = {"kinds": EXP_KINDS, "bypass": 0, "delays": {"claim_to_approval": 1, "approval_to_payment": 3, "advance_to_claim": 8}}
TRADING_EXP_VARIANTS = ["Claim and reimburse", "Advance then claim", "Claim paid by journal"]
RETAIL_EXP_VARIANTS = ["Claim and reimburse", "Advance then claim"]  # a claim paid by journal is a Path exception here


def payroll_months(window_start, months: int) -> list:
	"""First days of the full months after the window start (Jun-Nov 2026 for a window opening late May)."""
	first = get_first_day(add_months(get_first_day(window_start), 1))
	out = [add_months(first, k) for k in range(months)]
	return [m for m in out if getdate(m) <= getdate(today())]


def _posting(month_start):
	"""Month end, or three days before today for the running month."""
	return min(get_last_day(month_start), add_days(getdate(today()), -3))


def _system_life(ctx: Ctx, doctype: str, name: str, at: datetime) -> None:
	"""Created + Submitted by Administrator: a document HRMS books by itself (accrual journal)."""
	for event, ts in (("Created", at), ("Submitted", at + timedelta(seconds=30))):
		frappe.get_doc(
			{"doctype": "Intel Event", "ref_doctype": doctype, "ref_name": name, "company": ctx.company, "event": event, "ts": ts, "user": "Administrator", "ts_quality": "Exact", "source": "System"}
		).insert(ignore_permissions=True)
		ctx.events += 1
	frappe.db.set_value(doctype, name, {"creation": at, "modified": at + timedelta(seconds=30)}, update_modified=False)


# ---------------------------------------------------------------- payroll


def htp_truth(company, profile, months, seed, users, start, commit, existing, variants) -> dict:
	key = HTP_MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	if done == str(seed) and existing:
		return existing
	if done:
		frappe.throw(f"{company} already has payroll demo data (seed {done}) without matching ground truth; call reset() first")
	masters = ch.ensure_hr_masters(company, users["Asha"])
	rng = random.Random(f"{seed}:htp:{company}")
	ctx = Ctx(company, users, rng)
	assignments = []
	for employee in masters["employees"]:
		ssa = ch.assign_structure(company, employee, masters["structure"], rng.randrange(30000, 90000, 1000), ASSIGNED_FROM)
		ctx.life("Salary Structure Assignment", ssa, "Hema", ASSIGNED_FROM)
		assignments.append(ssa)
	_commit(commit)
	run_months = payroll_months(start, months)
	direct_month = min(2, len(run_months) - 1)
	direct_emps = rng.sample(masters["employees"], profile["direct_slips"]) if profile["direct_slips"] else []
	hr_bank = set(rng.sample(range(len(run_months)), min(profile["hr_bank_entries"], len(run_months))))
	runs, direct = [], []
	for i, month in enumerate(run_months):
		exclude = direct_emps if i == direct_month else []
		runs.append(_payroll_month(ctx, company, month, masters["bank"], exclude, i in hr_bank, profile["delays"]["payroll_to_bank"]))
		if exclude:
			direct += [_direct_slip(ctx, company, employee, month) for employee in exclude]
		_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	summary = summarize_htp(runs, direct, assignments, ctx.events)
	summary["planted"] = profile
	summary["path_exception_slips"] = [] if "Direct salary slip" in variants else sorted(direct)
	return summary


def _payroll_month(ctx: Ctx, company: str, month, bank: str, exclude, by_hr: bool, delay: int) -> dict:
	posting = _posting(month)
	run = ch.run_payroll(company, month, posting, bank, exclude)
	submitted = ctx.life("Payroll Entry", run["payroll_entry"], "Hema", posting)
	for k, slip in enumerate(run["slips"]):
		created = submitted + timedelta(minutes=1 + k)
		done = created + timedelta(minutes=30)
		ctx.event("Salary Slip", slip, "Created", created, "Hema")
		ctx.event("Salary Slip", slip, "Submitted", done, "Hema")
		ctx.stamp("Salary Slip", slip, "Hema", created, done)
	_system_life(ctx, "Journal Entry", run["accrual"], submitted + timedelta(minutes=60))
	paid_on = min(add_days(posting, delay), add_days(getdate(today()), -1))
	bank_je = ch.pay_salaries(run["payroll_entry"], paid_on)
	ctx.life("Journal Entry", bank_je, "Hema" if by_hr else "Meena", paid_on)
	return {**run, "bank": bank_je, "by_hr": by_hr, "dates": {"payroll": str(posting), "bank": str(paid_on)}}


def _direct_slip(ctx: Ctx, company: str, employee: str, month) -> str:
	slip = ch.direct_slip(company, employee, month, _posting(month))
	ctx.life("Salary Slip", slip, "Hema", _posting(month))
	return slip


def summarize_htp(runs: list, direct: list, assignments: list, events: int) -> dict:
	return {
		"payroll_entries": sorted(r["payroll_entry"] for r in runs),
		"slips": sum(len(r["slips"]) for r in runs),
		"accrual_entries": sorted(r["accrual"] for r in runs),
		"bank_entries": sorted(r["bank"] for r in runs),
		"direct_slips": sorted(direct),
		"assignments": sorted(assignments),
		"role_violation_jes": sorted(r["bank"] for r in runs if r["by_hr"]),
		# one case per Payroll Entry; each assignment (dated before the window: unmeasured) and each direct slip is an orphan
		"cases": len(runs) + len(assignments) + len(direct),
		"orphans": len(assignments) + len(direct),
		"unmeasured": len(assignments),
		"events": events,
		"median_delay_days": {"payroll_to_bank": ground_truth._median_days([{"dates": r["dates"]} for r in runs], "payroll", "bank")},
		"documents": {"Payroll Entry": len(runs), "Salary Slip": sum(len(r["slips"]) for r in runs) + len(direct), "Salary Structure Assignment": len(assignments)},
	}


# ---------------------------------------------------------------- expense


def _exp_plan(rng, n: int, profile: dict, window_start, employees: list) -> list[dict]:
	kinds = _quota(rng, n, profile["kinds"])
	claims = [i for i in range(n) if kinds[i] == "claim"]
	bypass = set(rng.sample(claims, min(profile["bypass"], len(claims))))
	window_days = date_diff(today(), window_start)
	d = profile["delays"]
	plans = []
	for i in range(n):
		p = {"i": i, "kind": kinds[i], "bypass": i in bypass, "employee": rng.choice(employees), "type": rng.choice(list(ch.CLAIM_TYPES)), "amount": rng.randrange(800, 15000, 50)}
		o = {"claim": 0}
		if p["kind"] == "advance":
			o = {"advance": 0, "advance_pe": 1, "claim": 1 + _delay(rng, d["advance_to_claim"])}
		o["approval"] = o["claim"] + _delay(rng, d["claim_to_approval"])
		if p["kind"] != "advance":
			o["payment"] = o["approval"] + _delay(rng, d["approval_to_payment"])
		p["offsets"] = o
		span = max(o.values())
		p["day0"] = add_days(window_start, rng.randint(1, max(1, window_days - span - 2)))
		plans.append(p)
	plans.sort(key=lambda p: (getdate(p["day0"]), p["i"]))
	return plans


def exp_truth(company, profile, n, seed, users, start, commit, existing, variants) -> dict:
	key = EXP_MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	if done == str(seed) and existing:
		return existing
	if done:
		frappe.throw(f"{company} already has expense demo data (seed {done}) without matching ground truth; call reset() first")
	masters = ch.ensure_hr_masters(company, users["Asha"])
	ch.ensure_expense_workflow()
	_commit(commit)
	rng = random.Random(f"{seed}:exp:{company}")
	ctx = Ctx(company, users, rng)
	records = []
	for p in _exp_plan(rng, n, profile, start, masters["employees"]):
		records.append(_exp_execute(ctx, p, company))
		_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	summary = summarize_exp(records, ctx.events)
	summary["planted"] = {k: profile[k] for k in ("kinds", "bypass", "delays")}
	summary["path_exception_jes"] = [] if "Claim paid by journal" in variants else summary["journal_jes"]
	return summary


def _exp_execute(ctx: Ctx, p: dict, company: str) -> dict:
	day = lambda key: add_days(p["day0"], p["offsets"][key])  # noqa: E731
	rec = {"kind": p["kind"], "bypass": p["bypass"], "dates": {k: str(day(k)) for k in p["offsets"]}}
	advance = None
	if p["kind"] == "advance":
		advance = ch.make_advance(company, p["employee"], p["amount"], day("advance"))
		_two_hands(ctx, "Employee Advance", advance, day("advance"), "Kiran", "Asha")
		rec["advance"] = advance
		rec["advance_pe"] = ch.pay_employee("Employee Advance", advance, day("advance_pe"))
		ctx.life("Payment Entry", rec["advance_pe"], "Meena", day("advance_pe"))
	claim = ch.make_claim(company, p["employee"], ctx.users["Asha"], p["amount"], day("claim"), p["type"], advance)
	created = ctx.ts(day("claim"))
	ctx.event("Expense Claim", claim.name, "Created", created, "Kiran")
	rec["claim"] = claim.name
	if p["bypass"]:
		submitted = _bypass(ctx, claim, day("approval"))
	else:
		submitted = _approve(ctx, claim.name, day("approval"))
	ctx.stamp("Expense Claim", claim.name, "Kiran", created, submitted)
	if p["kind"] == "claim":
		rec["pe"] = ch.pay_employee("Expense Claim", claim.name, day("payment"))
		ctx.life("Payment Entry", rec["pe"], "Meena", day("payment"))
	elif p["kind"] == "journal":
		rec["je"] = ch.pay_claim_by_journal(claim.name, day("payment"))
		ctx.life("Journal Entry", rec["je"], "Meena", day("payment"))
	return rec


def _two_hands(ctx: Ctx, doctype: str, name: str, day, maker: str, submitter: str) -> None:
	created = ctx.ts(day)
	submitted = created + timedelta(minutes=ctx.rng.randint(30, 180))
	ctx.event(doctype, name, "Created", created, maker)
	ctx.event(doctype, name, "Submitted", submitted, submitter)
	ctx.stamp(doctype, name, maker, created, submitted)


def _approve(ctx: Ctx, claim: str, day) -> datetime:
	"""Real workflow: Asha (Expense Approver) approves, which sets approval_status and submits the claim."""
	frappe.set_user(ctx.users["Asha"])
	try:
		apply_workflow(frappe.get_doc("Expense Claim", claim), "Approve")
	finally:
		frappe.set_user("Administrator")
	approved = ctx.ts(day, 10 * 60, 240)
	ctx.event("Expense Claim", claim, "State Changed", approved, "Asha", ch.APPROVED)
	ctx.event("Expense Claim", claim, "Submitted", approved + timedelta(minutes=1), "Asha", ch.APPROVED)
	return approved + timedelta(minutes=1)


def _bypass(ctx: Ctx, claim, day) -> datetime:
	"""Demo-only: approval_status typed in and the claim submitted without passing the workflow's Approved state."""
	claim.approval_status = "Approved"
	claim.flags.ignore_permissions = True
	claim.submit()
	frappe.db.set_value("Expense Claim", claim.name, "workflow_state", "Draft", update_modified=False)
	submitted = ctx.ts(day, 10 * 60, 240)
	ctx.event("Expense Claim", claim.name, "Submitted", submitted, "Asha", "Draft")
	return submitted


def summarize_exp(records: list[dict], events: int) -> dict:
	n = len(records)
	of = lambda kind: [r for r in records if r["kind"] == kind]  # noqa: E731
	pct = ground_truth._pct
	return {
		"chains": n,
		"cases": n,  # one per Expense Claim
		"orphans": 0,
		"events": events,
		"kinds": {k: len(of(k)) for k in EXP_KINDS},
		"mix_pct": {k: pct(len(of(k)), n) for k in EXP_KINDS},
		"pe_claims": sorted(r["claim"] for r in of("claim")),
		"advance_claims": sorted(r["claim"] for r in of("advance")),
		"journal_claims": sorted(r["claim"] for r in of("journal")),
		"advances": sorted(r["advance"] for r in of("advance")),
		"journal_jes": sorted(r["je"] for r in of("journal")),
		"approval_bypass_claims": sorted(r["claim"] for r in records if r["bypass"]),
		"median_delay_days": {"approval_to_payment": ground_truth._median_days([r for r in records if "payment" in r["dates"]], "approval", "payment")},
		"documents": {"Expense Claim": n, "Employee Advance": len(of("advance")), "Payment Entry": sum(1 for r in records if r.get("pe")) + len(of("advance"))},
	}


# ---------------------------------------------------------------- reset


def demo_docs(company: str, doctype: str) -> list[str]:
	"""Demo HR documents: those of the company's demo employees (Intel <abbr> Staff NN), journals referencing their payroll / claims."""
	abbr = frappe.get_cached_value("Company", company, "abbr")
	employees = frappe.get_all("Employee", filters={"company": company, "first_name": ["like", f"Intel {abbr} Staff %"]}, pluck="name")
	if doctype == "Journal Entry":
		refs = frappe.get_all("Journal Entry Account", filters={"reference_type": ["in", ["Payroll Entry", "Expense Claim", "Employee Advance"]], "party": ["in", employees or [""]]}, pluck="parent", distinct=True)
		payroll = frappe.get_all("Payroll Entry", filters={"company": company, "payment_account": ch.acct(company, ch.BANK)}, pluck="name")
		refs += frappe.get_all("Journal Entry Account", filters={"reference_type": "Payroll Entry", "reference_name": ["in", payroll or [""]]}, pluck="parent", distinct=True)
		return frappe.get_all(doctype, filters={"name": ["in", refs or [""]]}, pluck="name", order_by="creation desc")
	if doctype == "Payroll Entry":
		return frappe.get_all(doctype, filters={"company": company, "payment_account": ch.acct(company, ch.BANK)}, pluck="name", order_by="creation desc")
	if doctype == "Payment Entry":
		return frappe.get_all(doctype, filters={"company": company, "party_type": "Employee", "party": ["in", employees or [""]]}, pluck="name", order_by="creation desc")
	return frappe.get_all(doctype, filters={"company": company, "employee": ["in", employees or [""]]}, pluck="name", order_by="creation desc")
