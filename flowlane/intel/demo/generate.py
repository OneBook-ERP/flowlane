"""Demo P2P history for two companies with planted patterns, plus a verifiable ground truth.

`run()` builds masters, a PO Approval workflow, backdated chains (ERPNext mappers) with Intel Events written
directly at planted timestamps, then To-Be designs and Signed packs. `reset()` removes the demo documents.
"""

import json
import math
import random
from contextlib import contextmanager
from datetime import datetime, timedelta

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import add_days, date_diff, getdate, today

from flowlane.intel.demo import chains, ground_truth, masters

CYCLE = "P2P"
LARGE_SHARE = 0.30
DEFAULT_ABBR = {"Demo Trading Co": "DTC", "Demo Retail Co": "DRC"}

# Planted behaviour per company. `delays` are median days per hop.
TRADING = {
	"starts": {"mr": 62, "so": 21, "direct": 17},
	"skip_pr": 22,
	"rework": 6,
	"pay": {"pi": 70, "adv": 10, "none": 20},
	"returns": 0,
	"violations": True,
	"delays": {"mr_to_po": 2, "so_to_po": 2, "po_to_pr": 7, "pr_to_pi": 3, "pi_to_pe": 14},
}
RETAIL = {
	"starts": {"mr": 80, "direct": 20},
	"skip_pr": 0,
	"rework": 0,
	"pay": {"pi": 70, "adv": 0, "none": 30},
	"returns": 3,
	"violations": False,
	"delays": {"mr_to_po": 1, "so_to_po": 1, "po_to_pr": 3, "pr_to_pi": 2, "pi_to_pe": 10},
}
TRADING_VARIANTS = ["Standard", "Skip receipt", "Make-to-order direct", "Advance payment against PO"]
RETAIL_VARIANTS = ["Standard"]
MARKER = "flowlane_intel_demo_{}"
O2C_MARKER = "flowlane_intel_demo_o2c_{}"

# Order-to-cash planted behaviour. `sibf` = invoice before delivery (SO -> SI), `violations` = Sales Orders submitted by Ravi.
TRADING_O2C = {
	"starts": {"quotation": 58, "direct": 42},
	"sibf": 9,
	"returns": 3,
	"pay": {"si": 75, "none": 25},
	"violations": 4,
	"delays": {"q_to_so": 3, "so_to_dn": 5, "dn_to_si": 2, "so_to_si": 2, "si_to_dn": 6, "si_to_pe": 15},
}
RETAIL_O2C = {
	"starts": {"direct": 100},
	"sibf": 0,
	"returns": 2,
	"pay": {"si": 80, "none": 20},
	"violations": 0,
	"delays": {"q_to_so": 1, "so_to_dn": 2, "dn_to_si": 1, "so_to_si": 1, "si_to_dn": 3, "si_to_pe": 8},
}
TRADING_O2C_VARIANTS = ["Standard", "Direct SO"]
RETAIL_O2C_VARIANTS = ["Standard", "Direct SO"]


def run(
	companies=("Demo Trading Co", "Demo Retail Co"),
	months=6,
	p2p_per_company=120,
	seed=42,
	commit=True,
	design=True,
	write_file=True,
	cycles=("P2P", "O2C", "MFG", "INV", "HTP", "EXP", "LEAD", "DEAL"),
	o2c_per_company=150,
	mfg_per_company=80,
	inv_per_company=120,
	exp_per_company=60,
	crm_scale=1.0,
):
	"""Generate the demo data (idempotent per company, cycle and seed); returns the ground truth.

	`cycles` selects what to build: `run(cycles=("O2C",))` leaves existing P2P documents, truth and packs untouched.
	Inventory truth counts only its own tagged opening receipt; verify adds other cycles' receipts live.
	"""
	from flowlane.intel.demo import generate_mfg as gm

	if "hrms" not in frappe.get_installed_apps():
		cycles = tuple(c for c in cycles if c not in ("HTP", "EXP"))  # payroll and expense need the hrms app
	if "crm" not in frappe.get_installed_apps():
		cycles = tuple(c for c in cycles if c not in ("LEAD", "DEAL"))  # lead and deal cycles need the crm app
	start = masters.window_start(months)
	truth = ground_truth.load() if write_file else {}
	truth.setdefault("companies", {})
	truth.update(seed=seed, window={"start": str(start), "end": today()})
	with _capture_off():
		masters.ensure_fiscal_years(start)
		users = masters.ensure_users(start)
		masters.ensure_masters()
		masters.ensure_po_workflow()
		_commit(commit)
		for company, p2p, o2c, mfg in zip(companies, (TRADING, RETAIL), (TRADING_O2C, RETAIL_O2C), (gm.TRADING_MFG, gm.RETAIL_MFG), strict=False):
			entry = truth["companies"].setdefault(company, {})
			save = lambda: write_file and ground_truth.save(truth)  # noqa: E731
			if "P2P" in cycles:
				entry.update(_company_truth(company, p2p, months, p2p_per_company, seed, users, start, commit, truth))
				save()  # before the design step, so a design failure never loses the marker's truth
				if design:
					entry["design"] = _design(company, TRADING_VARIANTS if p2p is TRADING else RETAIL_VARIANTS, start, commit)
					save()
			if "O2C" in cycles:
				entry["o2c"] = _o2c_truth(company, o2c, o2c_per_company, seed, users, start, commit, entry.get("o2c"))
				save()
				if design:
					entry["o2c"]["design"] = _design(company, TRADING_O2C_VARIANTS if o2c is TRADING_O2C else RETAIL_O2C_VARIANTS, start, commit, "O2C")
					save()
			trading = mfg is gm.TRADING_MFG
			mfg_variants = gm.TRADING_MFG_VARIANTS if trading else gm.RETAIL_MFG_VARIANTS
			inv_variants = gm.TRADING_INV_VARIANTS if trading else gm.RETAIL_INV_VARIANTS
			if "MFG" in cycles:
				entry["mfg"] = gm.mfg_truth(company, mfg, mfg_per_company, seed, users, start, commit, entry.get("mfg"), mfg_variants)
				save()
				if design:
					entry["mfg"]["design"] = _design(company, mfg_variants, start, commit, "MFG")
					save()
			if "INV" in cycles:
				entry["inv"] = gm.inv_truth(company, gm.INV_PROFILE, inv_per_company, seed, users, start, commit, entry.get("inv"), inv_variants)
				save()
				if design:
					entry["inv"]["design"] = _design(company, inv_variants, start, commit, "INV")
					save()
			if "HTP" in cycles or "EXP" in cycles:
				_hrms(entry, company, trading, months, exp_per_company, seed, users, start, commit, design, cycles, save)
			if "LEAD" in cycles or "DEAL" in cycles:
				_crm(entry, company, trading, seed, users, start, commit, design, save, crm_scale)
	return truth


def _crm(entry, company, trading, seed, users, start, commit, design, save, scale=1.0) -> None:
	"""Leads and deals are generated together (a deal is born from its lead); LEAD and DEAL truths are derived."""
	from flowlane.intel.demo import generate_crm as gc

	gc.ensure_crm_users(users)
	profile = gc.scaled(gc.TRADING_CRM if trading else gc.RETAIL_CRM, scale)
	entry["crm"] = gc.crm_truth(company, profile, seed, users, start, commit, entry.get("crm"))
	save()
	for cycle, key, variants, derive in (
		("LEAD", "lead", gc.TRADING_LEAD_VARIANTS if trading else gc.RETAIL_LEAD_VARIANTS, gc.lead_truth),
		("DEAL", "deal", gc.TRADING_DEAL_VARIANTS if trading else gc.RETAIL_DEAL_VARIANTS, gc.deal_truth),
	):
		entry[key] = derive(entry["crm"], variants)
		if design:
			entry[key]["design"] = _design(company, variants, start, commit, cycle)
		save()


def _hrms(entry, company, trading, months, exp_n, seed, users, start, commit, design, cycles, save) -> None:
	from flowlane.intel.demo import generate_hrms as gh

	if "HTP" in cycles:
		variants = gh.TRADING_HTP_VARIANTS if trading else gh.RETAIL_HTP_VARIANTS
		entry["htp"] = gh.htp_truth(company, gh.TRADING_HTP if trading else gh.RETAIL_HTP, months, seed, users, start, commit, entry.get("htp"), variants)
		save()
		if design:
			entry["htp"]["design"] = _design(company, variants, start, commit, "HTP")
			save()
	if "EXP" in cycles:
		variants = gh.TRADING_EXP_VARIANTS if trading else gh.RETAIL_EXP_VARIANTS
		entry["exp"] = gh.exp_truth(company, gh.TRADING_EXP if trading else gh.RETAIL_EXP, exp_n, seed, users, start, commit, entry.get("exp"), variants)
		save()
		if design:
			entry["exp"]["design"] = _design(company, variants, start, commit, "EXP")
			save()


@contextmanager
def _capture_off():
	"""Generated history carries planted Intel Events, so live capture must not add its own."""
	from flowlane.intel.govern import capture

	was = frappe.db.get_single_value("Intel Settings", "enable_event_capture")
	frappe.db.set_single_value("Intel Settings", "enable_event_capture", 0)
	capture.clear_cache()
	try:
		yield
	finally:
		frappe.db.set_single_value("Intel Settings", "enable_event_capture", was or 0)
		capture.clear_cache()


def _commit(commit):
	if commit:
		frappe.db.commit()


# ---------------------------------------------------------------- planning


def _quota(rng, n: int, shares: dict) -> list:
	"""n labels distributed by percentage shares (largest remainder), shuffled."""
	total = sum(shares.values())
	raw = {k: n * v / total for k, v in shares.items()}
	counts = {k: math.floor(v) for k, v in raw.items()}
	for k in sorted(raw, key=lambda k: raw[k] - counts[k], reverse=True)[: n - sum(counts.values())]:
		counts[k] += 1
	labels = [k for k, c in counts.items() for _ in range(c)]
	rng.shuffle(labels)
	return labels


def _flags(rng, n: int, pct: float, among: list[int] | None = None) -> set[int]:
	pool = list(range(n)) if among is None else list(among)
	rng.shuffle(pool)
	return set(pool[: round(n * pct / 100)])


def _delay(rng, median_days: int) -> int:
	return max(1, round(rng.gauss(median_days, median_days * 0.3)))


def _plan(rng, n: int, profile: dict, window_start, users: dict) -> list[dict]:
	starts = _quota(rng, n, profile["starts"])
	pay = _quota(rng, n, profile["pay"])
	skip = _flags(rng, n, profile["skip_pr"])
	rework = _flags(rng, n, profile["rework"])
	returns = _flags(rng, n, profile["returns"], [i for i in range(n) if i not in skip])
	large = _flags(rng, n, LARGE_SHARE * 100)
	roles = _violation_roles(rng, n, profile, large)
	window_days = date_diff(today(), window_start)
	plans = []
	for i in range(n):
		p = {
			"i": i,
			"start": starts[i],
			"pay": pay[i],
			"skip_pr": i in skip,
			"rework": i in rework,
			"ret": i in returns,
			"large": i in large,
			"violation": roles.get(i),
			"supplier": masters.SUPPLIERS[rng.randrange(len(masters.SUPPLIERS))],
			"mr_user": "Ravi" if rng.random() < 0.6 else "Arjun",
		}
		p["item"] = rng.choice(masters.SERVICE_ITEMS if p["skip_pr"] else masters.STOCK_ITEMS)
		p["qty"], p["rate"] = _amount(rng, p["large"])
		p["offsets"] = _offsets(rng, p, profile["delays"])
		span = max(p["offsets"].values())
		p["day0"] = add_days(window_start, rng.randint(0, max(0, window_days - span - 1)))
		plans.append(p)
	plans.sort(key=lambda p: (getdate(p["day0"]), p["i"]))
	return plans


def _violation_roles(rng, n: int, profile: dict, large: set) -> dict:
	if not profile["violations"]:
		return {}
	arjun = min(5, max(1, round(5 * n / 120)))
	bypass = min(4, max(1, round(4 * n / 120)))
	big = sorted(large)
	rng.shuffle(big)
	small = [i for i in range(n) if i not in large]
	rng.shuffle(small)
	return {**{i: "role" for i in small[:arjun]}, **{i: "bypass" for i in big[:bypass]}}


def _amount(rng, large: bool) -> tuple[int, int]:
	qty = rng.randint(10, 60)
	if large:
		target = rng.randint(55000, 180000)
		rate = math.ceil(target / qty / 10) * 10
		while qty * rate <= 50000:
			rate += 10
	else:
		target = rng.randint(4000, 45000)
		rate = max(10, math.floor(target / qty / 10) * 10)
	return qty, rate


def _offsets(rng, p: dict, delays: dict) -> dict:
	"""Day offsets from the chain's first day for each document it will create."""
	o = {}
	po = 0
	if p["start"] == "mr":
		o["mr"] = 0
		po = _delay(rng, delays["mr_to_po"])
	elif p["start"] == "so":
		o["so"] = 0
		po = _delay(rng, delays["so_to_po"])
	o["po"] = po
	if p["skip_pr"]:
		inv = po + _delay(rng, delays["pr_to_pi"]) + 2
	else:
		o["pr"] = po + _delay(rng, delays["po_to_pr"])
		inv = o["pr"] + _delay(rng, delays["pr_to_pi"])
		if p["ret"]:
			o["ret"] = o["pr"] + rng.randint(2, 6)
	o["pi"] = inv
	if p["rework"]:
		o["pi2"] = inv + rng.randint(1, 3)
		inv = o["pi2"]
	if p["pay"] == "pi":
		o["pe"] = inv + _delay(rng, delays["pi_to_pe"])
	elif p["pay"] == "adv":
		o["adv"] = po + rng.randint(0, 1)  # ERPNext only allows an advance against an unbilled PO
	return o


# ---------------------------------------------------------------- execution


class Ctx:
	"""Per-company generation context: stamps documents and writes Intel Events at planted timestamps."""

	def __init__(self, company: str, users: dict, rng):
		self.company, self.users, self.rng = company, users, rng
		self.events = 0

	def ts(self, day, minutes_from=9 * 60, spread=180) -> datetime:
		base = datetime.combine(getdate(day), datetime.min.time())
		return base + timedelta(minutes=minutes_from + self.rng.randrange(spread), seconds=self.rng.randrange(60))

	def event(self, doctype, name, event, ts, who, workflow_state=None) -> None:
		user = self.users[who]
		frappe.get_doc(
			{
				"doctype": "Intel Event",
				"ref_doctype": doctype,
				"ref_name": name,
				"company": self.company,
				"event": event,
				"ts": ts,
				"user": user,
				"lane": masters.USERS[who][1],
				"ts_quality": "Exact",
				"source": "System",
				"workflow_state": workflow_state,
			}
		).insert(ignore_permissions=True)
		self.events += 1

	def stamp(self, doctype, name, who, created, modified) -> None:
		user = self.users[who]
		frappe.db.set_value(
			doctype, name, {"creation": created, "modified": modified, "owner": user, "modified_by": user}, update_modified=False
		)

	def life(self, doctype, name, who, day, workflow_state=None, first="Created") -> datetime:
		"""Standard Created + Submitted pair for a document made by `who` on `day`; returns the submit time."""
		created = self.ts(day)
		submitted = created + timedelta(minutes=self.rng.randint(5, 40))
		self.event(doctype, name, first, created, who)
		self.event(doctype, name, "Submitted", submitted, who, workflow_state)
		self.stamp(doctype, name, who, created, submitted)
		return submitted


def _execute(ctx: Ctx, p: dict, customer: str, company: str) -> dict:
	day = lambda key: add_days(p["day0"], p["offsets"][key])  # noqa: E731
	rec = {"start": p["start"], "dates": {}, "po_total": 0, "violation": p["violation"], "rework": p["rework"]}

	def doc_day(key, doc_key):
		rec["dates"][doc_key] = str(day(key))
		return day(key)

	mr = so = None
	if p["start"] == "mr":
		mr = chains.make_material_request(company, p["item"], p["qty"], doc_day("mr", "mr"))
		ctx.life("Material Request", mr, p["mr_user"], day("mr"))
		rec["mr"] = mr
	elif p["start"] == "so":
		so = chains.make_sales_order(company, customer, p["item"], p["qty"], p["rate"], doc_day("so", "so"))
		ctx.life("Sales Order", so, "Neha", day("so"))
		rec["so"] = so
	po = _purchase_order(ctx, p, company, doc_day("po", "po"), mr, so, rec)
	if p["pay"] == "adv":
		pe = chains.make_payment("Purchase Order", po, day("adv"))
		ctx.life("Payment Entry", pe, "Meena", day("adv"))
		rec["adv_pe"] = pe
	if p["skip_pr"]:
		src = ("Purchase Order", po)
	else:
		pr = chains.make_receipt(po, doc_day("pr", "pr"))
		ctx.life("Purchase Receipt", pr, "Arjun", day("pr"))
		rec["pr"], src = pr, ("Purchase Receipt", pr)
		if p["ret"]:
			ret = chains.make_return(pr, doc_day("ret", "ret"))
			ctx.life("Purchase Receipt", ret, "Arjun", day("ret"))
			rec["ret"] = ret
	pi = chains.make_invoice(*src, doc_day("pi", "pi"))
	ctx.life("Purchase Invoice", pi, "Meena", day("pi"))
	rec["pi"] = rec["pi_final"] = pi
	if p["rework"]:
		rec["pi_final"] = _rework(ctx, pi, day("pi2"), rec)
	if p["pay"] == "pi":
		pe = chains.make_payment("Purchase Invoice", rec["pi_final"], doc_day("pe", "pe"))
		ctx.life("Payment Entry", pe, "Meena", day("pe"))
		rec["pe"] = pe
	return rec


def _rework(ctx: Ctx, pi: str, day2, rec: dict) -> str:
	new = chains.cancel_and_amend(pi, day2)
	cancelled = ctx.ts(day2, 9 * 60, 120)
	ctx.event("Purchase Invoice", pi, "Cancelled", cancelled, "Meena")
	frappe.db.set_value("Purchase Invoice", pi, {"modified": cancelled, "modified_by": ctx.users["Meena"]}, update_modified=False)
	ctx.life("Purchase Invoice", new, "Meena", day2, first="Amended")
	rec["dates"]["pi"] = str(day2)  # the live invoice's date drives downstream delays
	return new


def _purchase_order(ctx: Ctx, p: dict, company: str, day, mr, so, rec: dict) -> str:
	who = "Arjun" if p["violation"] == "role" else "Ravi"
	po = chains.insert_purchase_order(company, p["supplier"], p["item"], p["qty"], p["rate"], day, mr=mr, so=so)
	rec["po_total"] = po.grand_total
	assert (po.grand_total > masters.APPROVAL_LIMIT) == p["large"], f"amount plan broken for {po.name}"
	created = ctx.ts(day)
	ctx.event("Purchase Order", po.name, "Created", created, who)
	if p["large"] and p["violation"] != "bypass":
		_approve(ctx, po.name, created)
		rec["po"] = po.name
		return po.name
	po.submit()
	state = "Approved"
	if p["violation"] == "bypass":
		state = "Draft"  # demo-only: submitted without passing the approval state
		frappe.db.set_value("Purchase Order", po.name, "workflow_state", state, update_modified=False)
	submitted = created + timedelta(minutes=ctx.rng.randint(5, 40))
	ctx.event("Purchase Order", po.name, "Submitted", submitted, who, state)
	ctx.stamp("Purchase Order", po.name, who, created, submitted)
	rec["po"] = po.name
	return po.name


def _approve(ctx: Ctx, name: str, created: datetime) -> None:
	"""Real workflow: Ravi requests approval, Priya approves (which submits)."""
	for who, action, state in (("Ravi", "Request Approval", "Pending Approval"), ("Priya", "Approve", "Approved")):
		frappe.set_user(ctx.users[who])
		try:
			apply_workflow(frappe.get_doc("Purchase Order", name), action)
		finally:
			frappe.set_user("Administrator")
	pending = created + timedelta(minutes=ctx.rng.randint(5, 20))
	approved = pending + timedelta(minutes=ctx.rng.randint(60, 300))
	submitted = approved + timedelta(minutes=1)
	ctx.event("Purchase Order", name, "State Changed", pending, "Ravi", "Pending Approval")
	ctx.event("Purchase Order", name, "State Changed", approved, "Priya", "Approved")
	ctx.event("Purchase Order", name, "Submitted", submitted, "Priya", "Approved")
	ctx.stamp("Purchase Order", name, "Ravi", created, submitted)


def _company_truth(company, profile, months, n, seed, users, start, commit, truth) -> dict:
	key = MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	existing = truth["companies"].get(company)
	if done == str(seed) and existing:
		return existing  # already generated for this seed: no duplicates
	if done:  # marker without its truth (or another seed) would silently duplicate documents
		frappe.throw(f"{company} already has demo data (seed {done}) without matching ground truth; call reset() first")
	masters.ensure_company(company, DEFAULT_ABBR.get(company) or _abbr(company))
	_commit(commit)
	rng = random.Random(f"{seed}:{company}")
	customer = chains.ensure_customer()
	ctx = Ctx(company, users, rng)
	records = []
	for p in _plan(rng, n, profile, start, users):
		records.append(_execute(ctx, p, customer, company))
		_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	summary = ground_truth.summarize(records, ctx.events)
	summary["planted"] = {k: profile[k] for k in ("starts", "skip_pr", "rework", "pay", "returns", "delays")}
	return summary


def _abbr(company: str) -> str:
	return frappe.db.get_value("Company", company, "abbr") or "".join(w[0] for w in company.split()).upper()


# ---------------------------------------------------------------- order to cash


def _o2c_plan(rng, n: int, profile: dict, window_start) -> list[dict]:
	starts = _quota(rng, n, profile["starts"])
	pay = _quota(rng, n, profile["pay"])
	sibf = _flags(rng, n, profile["sibf"])
	returns = _flags(rng, n, profile["returns"], [i for i in range(n) if i not in sibf])
	count = min(n, max(1, round(profile["violations"] * n / 150))) if profile["violations"] else 0
	violations = set(rng.sample(range(n), count))
	window_days = date_diff(today(), window_start)
	plans = []
	for i in range(n):
		p = {
			"i": i,
			"start": starts[i],
			"pay": pay[i],
			"sibf": i in sibf,
			"ret": i in returns,
			"violation": "role" if i in violations else None,
			"item": masters.O2C_ITEMS[rng.randrange(len(masters.O2C_ITEMS))],
			"qty": rng.randint(5, 40),
			"rate": rng.randrange(100, 900, 10),
		}
		p["offsets"] = _o2c_offsets(rng, p, profile["delays"])
		span = max(p["offsets"].values())
		p["day0"] = add_days(window_start, rng.randint(0, max(0, window_days - span - 1)))
		plans.append(p)
	plans.sort(key=lambda p: (getdate(p["day0"]), p["i"]))
	return plans


def _o2c_offsets(rng, p: dict, delays: dict) -> dict:
	o = {}
	so = 0
	if p["start"] == "quotation":
		o["q"] = 0
		so = _delay(rng, delays["q_to_so"])
	o["so"] = so
	if p["sibf"]:
		o["si"] = so + _delay(rng, delays["so_to_si"])
		o["dn"] = o["si"] + _delay(rng, delays["si_to_dn"])
	else:
		o["dn"] = so + _delay(rng, delays["so_to_dn"])
		o["si"] = o["dn"] + _delay(rng, delays["dn_to_si"])
		if p["ret"]:  # returned after invoicing: the DN -> SI mapper nets returned quantity off the delivery
			o["ret"] = o["si"] + rng.randint(2, 6)
	if p["pay"] == "si":
		o["pe"] = o["si"] + _delay(rng, delays["si_to_pe"])
	return o


def _o2c_execute(ctx: Ctx, p: dict, customer: str, company: str) -> dict:
	day = lambda key: add_days(p["day0"], p["offsets"][key])  # noqa: E731
	rec = {"start": p["start"], "dates": {}, "violation": p["violation"], "sibf": p["sibf"]}

	def doc_day(key, doc_key):
		rec["dates"][doc_key] = str(day(key))
		return day(key)

	if p["start"] == "quotation":
		q = chains.make_quotation(company, customer, p["item"], p["qty"], p["rate"], doc_day("q", "q"))
		ctx.life("Quotation", q, "Sana", day("q"))
		so = chains.sales_order_from_quotation(q, doc_day("so", "so"))
		rec["quotation"] = q
	else:
		so = chains.make_sales_order(company, customer, p["item"], p["qty"], p["rate"], doc_day("so", "so"), delivery=add_days(day("so"), 7))
	ctx.life("Sales Order", so, "Ravi" if p["violation"] else "Sana", day("so"))
	rec["so"] = so
	if p["sibf"]:
		si = chains.make_sales_invoice("Sales Order", so, doc_day("si", "si"))
		ctx.life("Sales Invoice", si, "Meena", day("si"))
		dn = chains.make_delivery(so, doc_day("dn", "dn"))
		ctx.life("Delivery Note", dn, "Arjun", day("dn"))
		rec["dn"], rec["si"] = dn, si
	else:
		dn = chains.make_delivery(so, doc_day("dn", "dn"))
		ctx.life("Delivery Note", dn, "Arjun", day("dn"))
		rec["dn"] = dn
		si = chains.make_sales_invoice("Delivery Note", dn, doc_day("si", "si"))
		ctx.life("Sales Invoice", si, "Meena", day("si"))
		rec["si"] = si
		if p["ret"]:
			ret = chains.make_delivery_return(dn, doc_day("ret", "ret"))
			ctx.life("Delivery Note", ret, "Arjun", day("ret"))
			rec["ret"] = ret
	if p["pay"] == "si":
		pe = chains.make_payment("Sales Invoice", si, doc_day("pe", "pe"))
		ctx.life("Payment Entry", pe, "Meena", day("pe"))
		rec["pe"] = pe
	return rec


def _o2c_truth(company, profile, n, seed, users, start, commit, existing) -> dict:
	key = O2C_MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	if done == str(seed) and existing:
		return existing  # already generated for this seed: no duplicates
	if done:
		frappe.throw(f"{company} already has O2C demo data (seed {done}) without matching ground truth; call reset() first")
	masters.ensure_company(company, DEFAULT_ABBR.get(company) or _abbr(company))
	customer = masters.O2C_CUSTOMER
	# Sales Orders made for purchasing by the P2P generator (Neha, unmapped) are cases of the O2C cycle too: record them.
	p2p_sourced = sorted(frappe.get_all("Sales Order", filters={"company": company, "customer": "Demo Customer", "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0))
	chains.receive_stock(company, masters.O2C_ITEMS, masters.O2C_STOCK_QTY, add_days(start, -1))
	_commit(commit)
	rng = random.Random(f"{seed}:o2c:{company}")
	ctx = Ctx(company, users, rng)
	records = []
	for p in _o2c_plan(rng, n, profile, start):
		records.append(_o2c_execute(ctx, p, customer, company))
		_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	summary = ground_truth.summarize_o2c(records, ctx.events, p2p_sourced)
	summary["planted"] = {k: profile[k] for k in ("starts", "sibf", "returns", "pay", "violations", "delays")}
	return summary


# ---------------------------------------------------------------- designs and packs


def _design(company: str, variants: list[str], start, commit: bool, cycle: str = CYCLE) -> dict:
	from flowlane.intel.api import design as design_api
	from flowlane.intel.api import pack as pack_api
	from flowlane.intel.design import generate as design_generate
	from flowlane.intel.signoff import pack as pack_module

	pack_doctype = pack_module.PACK
	signed = frappe.db.get_value(pack_doctype, {"cycle": cycle, "company": company, "status": "Signed"}, "name", order_by="creation desc")
	m = design_generate._existing_map(cycle, company)
	have = json.loads(frappe.db.get_value("Flowlane Process Map", m, "intel_variants") or "[]") if m else []
	if signed and set(variants) <= set(have):
		return {"map": m, "pack": signed, "note": "already designed and signed"}
	frappe.set_user("Administrator")
	for name in frappe.get_all(pack_doctype, filters={"cycle": cycle, "company": company, "status": "In Review"}, pluck="name"):
		pack_module.withdraw(name)
	m = design_generate.generate_tobe(cycle, company, variants[:1])
	if variants[1:]:
		proposals = design_api.set_variants(m, variants)
		design_api.apply_proposals(m, [x["id"] for x in proposals if x["action"] == "add_connection"])
	design_generate.suggest_rules_and_roles(m)  # after the PO Approval workflow exists: captured as machine-checkable
	scopes = pack_api.prepare_submit(m)["scopes"]
	pack = pack_module.submit_for_review(m, [{"scope": s, "user": "Administrator", "designation": "Demo approver"} for s in scopes])
	pending = frappe.get_all("Intel Signatory", filters={"parent": pack, "parenttype": pack_doctype, "status": "Pending"}, pluck="scope")
	for scope in pending:  # lanes unchanged since the previous Signed version are Carried, not re-signed
		pack_module.act(pack, scope, "Approve", "Demo data: approved by Administrator")
	# Demo-only: back-date the signature to the start of the generated window so governance can be run over the history.
	frappe.db.set_value(pack_doctype, pack, "effective_from", datetime.combine(getdate(start), datetime.min.time()), update_modified=False)
	# Keep the packs ordered: any earlier version of this scope must predate the back-dated one (it was signed "before" it).
	before = datetime.combine(add_days(getdate(start), -1), datetime.min.time())
	for other in frappe.get_all(pack_doctype, filters={"cycle": cycle, "company": company, "status": ["in", ["Signed", "Superseded"]], "name": ["!=", pack]}, fields=["name", "effective_from"]):
		if other.effective_from and other.effective_from >= datetime.combine(getdate(start), datetime.min.time()):
			frappe.db.set_value(pack_doctype, other.name, "effective_from", before, update_modified=False)
	_commit(commit)
	version = frappe.db.get_value(pack_doctype, pack, "version")
	return {"map": m, "pack": pack, "version": version, "variants": variants, "scopes": scopes}


# ---------------------------------------------------------------- reset


def reset(companies=("Demo Trading Co", "Demo Retail Co"), commit=True) -> dict:
	"""Cancel and delete the generated demo documents and their Intel Events (not the masters, users, workflow or packs)."""
	removed = {}
	with _capture_off():
		for company in companies:
			removed[company] = {**_reset_crm(company), **_reset_hrms(company), **_reset_inventory(company), **_reset_o2c(company), **_reset_company(company)}
			for marker in (MARKER, O2C_MARKER, "flowlane_intel_demo_crm_{}", "flowlane_intel_demo_mfg_{}", "flowlane_intel_demo_inv_{}", "flowlane_intel_demo_htp_{}", "flowlane_intel_demo_exp_{}"):
				frappe.db.set_default(marker.format(frappe.scrub(company)), "")
				frappe.db.sql("delete from `tabDefaultValue` where defkey=%s and defvalue=''", marker.format(frappe.scrub(company)))
			_commit(commit)
	return removed


def _demo_docs(company: str, doctype: str) -> list[str]:
	if doctype == "Payment Entry":
		return frappe.get_all(doctype, filters={"company": company, "party": ["in", masters.SUPPLIERS]}, pluck="name", order_by="creation desc")
	if doctype in ("Purchase Order", "Purchase Receipt", "Purchase Invoice"):
		return frappe.get_all(doctype, filters={"company": company, "supplier": ["in", masters.SUPPLIERS]}, pluck="name", order_by="creation desc")
	if doctype == "Sales Order":
		return frappe.get_all(doctype, filters={"company": company, "customer": "Demo Customer"}, pluck="name", order_by="creation desc")
	names = frappe.get_all("Material Request Item", filters={"item_code": ["in", [*masters.STOCK_ITEMS, *masters.SERVICE_ITEMS]]}, pluck="parent", distinct=True)
	return frappe.get_all(doctype, filters={"company": company, "name": ["in", names or [""]]}, pluck="name", order_by="creation desc")


def _o2c_docs(company: str, doctype: str) -> list[str]:
	customer = masters.O2C_CUSTOMER
	if doctype == "Payment Entry":
		return frappe.get_all(doctype, filters={"company": company, "party": customer}, pluck="name", order_by="creation desc")
	if doctype == "Quotation":
		return frappe.get_all(doctype, filters={"company": company, "party_name": customer}, pluck="name", order_by="creation desc")
	if doctype == "Stock Entry":
		parents = frappe.get_all("Stock Entry Detail", filters={"item_code": ["in", masters.O2C_ITEMS]}, pluck="parent", distinct=True)
		return frappe.get_all(doctype, filters={"company": company, "name": ["in", parents or [""]]}, pluck="name", order_by="creation desc")
	return frappe.get_all(doctype, filters={"company": company, "customer": customer}, pluck="name", order_by="creation desc")


def _remove(doctype: str, names: list[str]) -> None:
	for name in names:
		doc = frappe.get_doc(doctype, name)
		doc.flags.ignore_permissions = True
		if doc.docstatus == 1:
			doc.cancel()
	for name in names:
		frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)


def _reset_crm(company: str) -> dict:
	"""Quotations handed over from demo deals, then deals, then leads (a deal links its lead), with their events."""
	if "crm" not in frappe.get_installed_apps():
		return {}
	from flowlane.intel.demo import chains_crm as cc

	abbr = frappe.get_cached_value("Company", company, "abbr")
	docs = {"Quotation": cc.demo_quotations(company), "CRM Deal": cc.demo_names("CRM Deal", abbr), "CRM Lead": cc.demo_names("CRM Lead", abbr)}
	for doctype, names in docs.items():
		if names:
			frappe.db.delete("Intel Event", {"ref_doctype": doctype, "ref_name": ["in", names]})
			frappe.db.delete("ToDo", {"reference_type": doctype, "reference_name": ["in", names]})
			# deleting the newest documents rewinds their naming series, so a regenerated lead or quotation can take a
			# removed one's name: its mined links must go with it
			for side in ("from", "to"):
				frappe.db.delete("Intel Doc Link", {f"{side}_doctype": doctype, f"{side}_name": ["in", names]})
		_remove(doctype, names)
	return {f"CRM {doctype}": len(names) for doctype, names in docs.items()}


def _reset_hrms(company: str) -> dict:
	"""Payments and journals first, then claims, advances, slips, payroll runs and assignments (demo employees only)."""
	if "hrms" not in frappe.get_installed_apps():
		return {}
	from flowlane.intel.demo import generate_hrms as gh

	counts = {}
	doctypes = ("Payment Entry", "Journal Entry", "Expense Claim", "Employee Advance", "Payroll Entry", "Salary Slip", "Salary Structure Assignment")
	docs = {doctype: gh.demo_docs(company, doctype) for doctype in doctypes}
	slips = frappe.get_all("Salary Slip", filters={"payroll_entry": ["in", docs["Payroll Entry"] or [""]]}, pluck="name")
	for doctype, names in [*docs.items(), ("Salary Slip", slips)]:  # events first: payroll cancel deletes its slips without force
		if names:
			frappe.db.delete("Intel Event", {"ref_doctype": doctype, "ref_name": ["in", names]})
	for doctype in doctypes:
		names = gh.demo_docs(company, doctype)
		if doctype == "Payroll Entry":  # cancelling a payroll run deletes its slips and cancels its journals
			for name in names:
				doc = frappe.get_doc(doctype, name)
				if doc.docstatus == 1:
					doc.flags.ignore_permissions = True
					doc.cancel()
				frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		else:
			_remove(doctype, [n for n in names if frappe.db.exists(doctype, n)])
		counts[f"HRMS {doctype}"] = len(names)
	# deleted vouchers leave their (cancelled) ledger rows behind: remove them, this company's only
	for voucher_type in ("Journal Entry", "Payment Entry", "Expense Claim", "Employee Advance"):
		gone = [n for n in docs.get(voucher_type, []) if not frappe.db.exists(voucher_type, n)]
		if gone:
			frappe.db.delete("GL Entry", {"company": company, "voucher_type": voucher_type, "voucher_no": ["in", gone]})
			frappe.db.delete("Payment Ledger Entry", {"company": company, "voucher_type": voucher_type, "voucher_no": ["in", gone]})
	return counts


def _reset_inventory(company: str) -> dict:
	"""Manufacturing and inventory documents first: stock entries before the work orders and requests they came from."""
	from flowlane.intel.demo import generate_mfg as gm

	counts = {}
	for doctype in ("Stock Reconciliation", "Stock Entry", "Work Order", "Production Plan", "Material Request"):
		names = gm.demo_docs(company, doctype)
		_remove(doctype, names)
		counts[f"MFG/INV {doctype}"] = len(names)
	return counts


def _reset_o2c(company: str) -> dict:
	counts = {}
	for doctype in ("Payment Entry", "Sales Invoice", "Delivery Note", "Sales Order", "Quotation", "Stock Entry"):
		names = _o2c_docs(company, doctype)
		_remove(doctype, names)
		counts[f"O2C {doctype}"] = len(names)
	return counts


def _reset_company(company: str) -> dict:
	counts = {}
	for doctype in ("Payment Entry", "Purchase Invoice", "Purchase Receipt", "Purchase Order", "Sales Order", "Material Request"):
		names = _demo_docs(company, doctype)
		_remove(doctype, names)
		counts[doctype] = len(names)
	events = frappe.get_all("Intel Event", filters={"company": company, "user": ["like", f"%@{masters.DOMAIN}"]}, pluck="name")
	for name in events:
		frappe.delete_doc("Intel Event", name, force=True, ignore_permissions=True)
	counts["Intel Event"] = len(events)
	return counts
