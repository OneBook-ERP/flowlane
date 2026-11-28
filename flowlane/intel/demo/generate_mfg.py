"""Manufacturing and inventory demo history: planted work-order and stock-movement chains plus their ground truth.

Called from `generate.run` for the MFG and INV cycles. Same conventions as the P2P/O2C generator: ERPNext builders
(chains_mfg), back-dated documents, Intel Events written at planted timestamps, one idempotence marker per company
and cycle, truth computed from what was actually created.
"""

import random
from datetime import timedelta

import frappe
from frappe.utils import add_days, date_diff, getdate, today

from flowlane.intel.demo import chains_mfg as cm
from flowlane.intel.demo import ground_truth, masters
from flowlane.intel.demo.generate import Ctx, _abbr, _commit, _delay, _flags, _quota

MFG_MARKER = "flowlane_intel_demo_mfg_{}"
INV_MARKER = "flowlane_intel_demo_inv_{}"
DEFAULT_ABBR = {"Demo Trading Co": "DTC", "Demo Retail Co": "DRC"}

# `starts`: planned mix of work orders; `violations`: Manufacture entries submitted by Ravi (Purchase lane).
TRADING_MFG = {
	"starts": {"standard": 70, "backflush": 20, "direct": 10},
	"violations": 3,
	"delays": {"pp_to_wo": 1, "wo_to_transfer": 2, "transfer_to_manufacture": 3, "wo_to_backflush": 4},
}
RETAIL_MFG = {
	"starts": {"standard": 100},
	"violations": 0,
	"delays": {"pp_to_wo": 1, "wo_to_transfer": 1, "transfer_to_manufacture": 2, "wo_to_backflush": 3},
}
TRADING_MFG_VARIANTS = ["Standard", "Make-to-order", "Direct WO"]
RETAIL_MFG_VARIANTS = ["Standard"]

# Retail does not design the direct transfer, so its direct moves are Path exceptions; Trading designs it.
INV_KINDS = {"requested": 60, "direct": 25, "issue": 10, "recon": 5}
INV_PROFILE = {"kinds": INV_KINDS, "delays": {"request_to_entry": 2}}
TRADING_INV_VARIANTS = ["Requested transfer", "Direct transfer", "Requested issue", "Direct receipt", "Stock count"]
RETAIL_INV_VARIANTS = ["Requested transfer", "Requested issue", "Direct receipt", "Stock count"]


def _items_of(doctype_items: str, items) -> list[str]:
	return frappe.get_all(doctype_items, filters={"item_code": ["in", list(items)]}, pluck="parent", distinct=True, limit_page_length=0)


# ---------------------------------------------------------------- manufacturing


def _mfg_plan(rng, n: int, profile: dict, window_start) -> list[dict]:
	starts = _quota(rng, n, profile["starts"])
	count = min(n, max(1, round(profile["violations"] * n / 80))) if profile["violations"] else 0
	violations = set(rng.sample(range(n), count))
	window_days = date_diff(today(), window_start)
	plans = []
	for i in range(n):
		p = {"i": i, "start": starts[i], "violation": i in violations, "item": rng.choice(list(cm.FINISHED)), "qty": rng.randint(5, 40)}
		p["offsets"] = _mfg_offsets(rng, p, profile["delays"])
		span = max(p["offsets"].values())
		p["day0"] = add_days(window_start, rng.randint(0, max(0, window_days - span - 1)))
		plans.append(p)
	plans.sort(key=lambda p: (getdate(p["day0"]), p["i"]))
	return plans


def _mfg_offsets(rng, p: dict, delays: dict) -> dict:
	"""Day offsets from the chain's first day. A work order made from scratch has no plan day."""
	o = {}
	wo = 0
	if p["start"] != "direct":
		o["pp"] = 0
		wo = _delay(rng, delays["pp_to_wo"])
	o["wo"] = wo
	if p["start"] == "backflush":
		o["mfg"] = wo + _delay(rng, delays["wo_to_backflush"])
	else:
		o["transfer"] = wo + _delay(rng, delays["wo_to_transfer"])
		o["mfg"] = o["transfer"] + _delay(rng, delays["transfer_to_manufacture"])
	return o


def _mfg_execute(ctx: Ctx, p: dict, company: str, boms: dict) -> dict:
	day = lambda key: add_days(p["day0"], p["offsets"][key])  # noqa: E731
	rec = {"start": p["start"], "dates": {}, "violation": p["violation"]}

	def doc_day(key):
		rec["dates"][key] = str(day(key))
		return day(key)

	bom, backflush = boms[p["item"]], p["start"] == "backflush"
	if p["start"] == "direct":
		wo = cm.make_work_order(company, p["item"], bom, p["qty"], doc_day("wo"))
	else:
		pp = cm.make_production_plan(company, p["item"], bom, p["qty"], doc_day("pp"))
		ctx.life("Production Plan", pp, "Mohan", day("pp"))
		rec["pp"] = pp
		wo = cm.work_orders_from_plan(pp, doc_day("wo"), skip_transfer=backflush)[0]
	ctx.life("Work Order", wo, "Mohan", day("wo"))
	rec["wo"] = wo
	if not backflush:
		se = cm.work_order_entry(wo, "Material Transfer for Manufacture", doc_day("transfer"), "10:00:00")
		ctx.life("Stock Entry", se, "Arjun", day("transfer"))
		rec["transfer"] = se
	fg = cm.work_order_entry(wo, "Manufacture", doc_day("mfg"), "15:00:00")
	_manufacture_events(ctx, fg, day("mfg"), p["violation"])
	rec["manufacture"] = fg
	return rec


def _manufacture_events(ctx: Ctx, name: str, day, violation: bool) -> None:
	"""Mohan books the finished goods; a planted violation is submitted by Ravi (Purchase lane) instead."""
	if not violation:
		ctx.life("Stock Entry", name, "Mohan", day)
		return
	created = ctx.ts(day, 14 * 60 + 30, 20)
	submitted = created + timedelta(minutes=ctx.rng.randint(5, 40))
	ctx.event("Stock Entry", name, "Created", created, "Mohan")
	ctx.event("Stock Entry", name, "Submitted", submitted, "Ravi")
	ctx.stamp("Stock Entry", name, "Ravi", created, submitted)


def mfg_truth(company, profile, n, seed, users, start, commit, existing, variants) -> dict:
	key = MFG_MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	if done == str(seed) and existing:
		return existing  # already generated for this seed: no duplicates
	if done:
		frappe.throw(f"{company} already has manufacturing demo data (seed {done}) without matching ground truth; call reset() first")
	masters.ensure_company(company, DEFAULT_ABBR.get(company) or _abbr(company))
	cm.ensure_item_masters()
	boms = cm.ensure_boms(company)
	rng = random.Random(f"{seed}:mfg:{company}")
	ctx = Ctx(company, users, rng)
	ctx.life("Stock Entry", cm.stock_up(company, cm.RAW_ITEMS, cm.RAW_STOCK_QTY, start), "Arjun", start)
	_commit(commit)
	records = []
	for p in _mfg_plan(rng, n, profile, start):
		records.append(_mfg_execute(ctx, p, company, boms))
		_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	summary = summarize_mfg(records, ctx.events)
	summary["planted"] = {k: profile[k] for k in ("starts", "violations", "delays")}
	# Standard designs the Work Order -> Manufacture hand-off, and paths are matched by (from, to, kind): a backflushed work
	# order is a mined mix (backflush_wos) but not a Path exception. Direct WO is designed in Trading, absent (unplanted) in Retail.
	summary["path_exception_wos"] = [] if "Direct WO" in variants else summary["direct_wos"]
	return summary


def summarize_mfg(records: list[dict], events: int) -> dict:
	n = len(records)
	count = lambda pred: sum(1 for r in records if pred(r))  # noqa: E731
	starts = {k: count(lambda r, k=k: r["start"] == k) for k in ("standard", "backflush", "direct")}
	pct = ground_truth._pct
	return {
		"chains": n,
		"cases": n,  # one per Work Order
		"orphans": 0,
		"events": events,
		"starts": starts,
		"start_mix_pct": {k: pct(v, n) for k, v in starts.items()},
		# Designed in Trading (Standard carries the Work Order -> Manufacture hand-off): not Path exceptions, but a mined mix the miner must reproduce
		"backflush_wos": sorted(r["wo"] for r in records if r["start"] == "backflush"),
		"direct_wos": sorted(r["wo"] for r in records if r["start"] == "direct"),
		"role_violation_ses": sorted(r["manufacture"] for r in records if r["violation"]),  # Manufacture entries submitted by Ravi
		"median_delay_days": {
			"wo_to_transfer": ground_truth._median_days(records, "wo", "transfer"),
			"transfer_to_manufacture": ground_truth._median_days(records, "transfer", "mfg"),
		},
		"documents": {
			"Production Plan": count(lambda r: r.get("pp")),
			"Work Order": n,
			"Stock Entry (transfer)": count(lambda r: r.get("transfer")),
			"Stock Entry (manufacture)": count(lambda r: r.get("manufacture")),
		},
	}


# ---------------------------------------------------------------- inventory


def _inv_plan(rng, n: int, profile: dict, window_start) -> list[dict]:
	kinds = _quota(rng, n, profile["kinds"])
	window_days = date_diff(today(), window_start)
	plans = []
	for i in range(n):
		p = {"i": i, "kind": kinds[i], "item": rng.choice(list(cm.INV_ITEMS)), "qty": rng.randint(5, 60)}
		p["offset"] = _delay(rng, profile["delays"]["request_to_entry"]) if p["kind"] in ("requested", "issue") else 0
		p["day0"] = add_days(window_start, rng.randint(0, max(0, window_days - p["offset"] - 1)))
		plans.append(p)
	plans.sort(key=lambda p: (getdate(p["day0"]), p["i"]))
	return plans


def _inv_execute(ctx: Ctx, p: dict, company: str) -> dict:
	stores, branch = cm.wh(company, "Stores"), cm.wh(company, cm.BRANCH)
	day0, day1 = p["day0"], add_days(p["day0"], p["offset"])
	rec = {"kind": p["kind"], "dates": {"day0": str(day0), "entry": str(day1)}}
	if p["kind"] == "requested":
		mr = cm.make_request(company, "Material Transfer", p["item"], p["qty"], day0, stores, branch)
		ctx.life("Material Request", mr, "Arjun", day0)
		se = cm.entry_from_request(mr, day1)
		rec.update(mr=mr, se=se)
		ctx.life("Stock Entry", se, "Arjun", day1)
	elif p["kind"] == "issue":
		mr = cm.make_request(company, "Material Issue", p["item"], p["qty"], day0, stores)
		ctx.life("Material Request", mr, "Arjun", day0)
		se = cm.entry_from_request(mr, day1)
		rec.update(mr=mr, se=se)
		ctx.life("Stock Entry", se, "Arjun", day1)
	elif p["kind"] == "direct":
		se = cm.make_move(company, "Material Transfer", p["item"], p["qty"], day0, stores, branch)
		rec["se"] = se
		ctx.life("Stock Entry", se, "Arjun", day0)
	else:
		sr = cm.make_reconciliation(company, p["item"], branch, ctx.rng.randint(20, 200), cm.INV_ITEMS[p["item"]], day0)
		rec["sr"] = sr
		ctx.life("Stock Reconciliation", sr, "Arjun", day0)
	return rec


def inv_truth(company, profile, n, seed, users, start, commit, existing, variants) -> dict:
	key = INV_MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	if done == str(seed) and existing:
		return existing
	if done:
		frappe.throw(f"{company} already has inventory demo data (seed {done}) without matching ground truth; call reset() first")
	masters.ensure_company(company, DEFAULT_ABBR.get(company) or _abbr(company))
	cm.ensure_item_masters()
	cm.ensure_warehouse(company, cm.BRANCH)
	rng = random.Random(f"{seed}:inv:{company}")
	ctx = Ctx(company, users, rng)
	ctx.life("Stock Entry", cm.stock_up(company, cm.INV_ITEMS, cm.INV_STOCK_QTY, start), "Arjun", start)
	_commit(commit)
	records = []
	for p in _inv_plan(rng, n, profile, start):
		records.append(_inv_execute(ctx, p, company))
		_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	# every Material Receipt of the company is an inventory case (direct receipt): this cycle's opening stock, the
	# manufacturing raw material and the order-to-cash opening stock
	receipts = sorted(frappe.get_all("Stock Entry", filters={"company": company, "purpose": "Material Receipt", "docstatus": 1}, pluck="name", limit_page_length=0))
	planted = {r["sr"] for r in records if r.get("sr")}
	others = sorted(set(frappe.get_all("Stock Reconciliation", filters={"company": company, "docstatus": 1}, pluck="name", limit_page_length=0)) - planted)
	summary = summarize_inv(records, ctx.events, receipts, others)
	# direct transfers are Path exceptions exactly where the design lacks the Direct transfer variant
	summary["path_exception_ses"] = [] if "Direct transfer" in variants else summary["direct_transfer_ses"]
	summary["planted"] = {"kinds": profile["kinds"], "delays": profile["delays"]}
	return summary


def summarize_inv(records: list[dict], events: int, receipts: list[str], other_recons: list[str]) -> dict:
	"""`other_recons`: the company's stock reconciliations not planted here (opening stock typed in by hand): orphan cases too."""
	n = len(records)
	of = lambda kind: [r for r in records if r["kind"] == kind]  # noqa: E731
	pct = ground_truth._pct
	return {
		"chains": n,
		"cases": sum(1 for r in records if r.get("se")) + len(receipts) + len(of("recon")) + len(other_recons),  # one per Stock Entry; reconciliations are orphan cases
		"orphans": len(of("recon")) + len(other_recons),
		"other_reconciliations": other_recons,
		"events": events,
		"kinds": {k: len(of(k)) for k in INV_KINDS},
		"mix_pct": {k: pct(len(of(k)), n) for k in INV_KINDS},
		"requested_transfer_ses": sorted(r["se"] for r in of("requested")),
		"direct_transfer_ses": sorted(r["se"] for r in of("direct")),
		"issue_ses": sorted(r["se"] for r in of("issue")),
		"reconciliations": sorted(r["sr"] for r in of("recon")),
		"receipts": receipts,
		"median_delay_days": {"request_to_entry": ground_truth._median_days([{"dates": {"a": r["dates"]["day0"], "b": r["dates"]["entry"]}} for r in records if r.get("mr")], "a", "b")},
		"documents": {
			"Material Request": sum(1 for r in records if r.get("mr")),
			"Stock Entry": sum(1 for r in records if r.get("se")),
			"Stock Reconciliation": len(of("recon")),
		},
	}


# ---------------------------------------------------------------- reset


def demo_docs(company: str, doctype: str) -> list[str]:
	"""Demo documents are those of the company carrying the manufacturing / inventory demo items."""
	items = [*cm.RAW_ITEMS, *cm.FINISHED, *cm.INV_ITEMS]
	if doctype == "Production Plan":
		names = _items_of("Production Plan Item", items)
	elif doctype == "Work Order":
		return frappe.get_all(doctype, filters={"company": company, "production_item": ["in", list(cm.FINISHED)]}, pluck="name", order_by="creation desc", limit_page_length=0)
	elif doctype == "Stock Entry":
		names = _items_of("Stock Entry Detail", items)
	elif doctype == "Stock Reconciliation":
		names = _items_of("Stock Reconciliation Item", items)
	else:
		names = _items_of("Material Request Item", cm.INV_ITEMS)
	return frappe.get_all(doctype, filters={"company": company, "name": ["in", names or [""]]}, pluck="name", order_by="creation desc", limit_page_length=0)
