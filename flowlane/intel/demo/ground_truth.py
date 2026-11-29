"""Ground truth for the demo data: what was planted, computed from what was actually created."""

import json
from statistics import median

import frappe
from frappe.utils import date_diff, getdate

FILE = ("private", "files", "intel_ground_truth.json")


def path() -> str:
	return frappe.get_site_path(*FILE)


def load() -> dict:
	try:
		with open(path()) as f:
			return json.load(f)
	except FileNotFoundError:
		return {}


def save(truth: dict) -> str:
	with open(path(), "w") as f:
		json.dump(truth, f, indent=2, sort_keys=True, default=str)
	return path()


def _pct(count: int, total: int) -> float:
	return round(100.0 * count / total, 1) if total else 0.0


def _median_days(records: list[dict], a: str, b: str):
	gaps = [date_diff(getdate(r["dates"][b]), getdate(r["dates"][a])) for r in records if a in r["dates"] and b in r["dates"]]
	return median(gaps) if gaps else None


def summarize(records: list[dict], events: int) -> dict:
	n = len(records)
	count = lambda pred: sum(1 for r in records if pred(r))  # noqa: E731
	starts = {k: count(lambda r, k=k: r["start"] == k) for k in ("mr", "so", "direct")}
	transitions = {
		"Material Request -> Purchase Order": starts["mr"],
		"Sales Order -> Purchase Order": starts["so"],
		"(new) -> Purchase Order": starts["direct"],
		"Purchase Order -> Purchase Receipt": count(lambda r: r.get("pr")),
		"Purchase Order -> Purchase Invoice": count(lambda r: not r.get("pr")),
		"Purchase Receipt -> Purchase Invoice": count(lambda r: r.get("pr")),
		"Purchase Invoice -> Payment Entry": count(lambda r: r.get("pe")),
		"Purchase Order -> Payment Entry": count(lambda r: r.get("adv_pe")),
		"Purchase Receipt -> Purchase Receipt (return)": count(lambda r: r.get("ret")),
		"Purchase Invoice -> Purchase Invoice (cancel & amend)": count(lambda r: r.get("rework")),
	}
	return {
		"chains": n,
		"cases": n,  # one per Purchase Order
		"orphans": 0,  # nothing planted without a Purchase Order
		"events": events,
		"start_mix_pct": {
			"MR->PO": _pct(starts["mr"], n),
			"SO->PO": _pct(starts["so"], n),
			"direct PO": _pct(starts["direct"], n),
		},
		"starts": starts,
		"transitions": transitions,
		"skip_pr_pct": _pct(count(lambda r: not r.get("pr")), n),
		"rework_pct": _pct(count(lambda r: r.get("rework")), n),
		"return_pct": _pct(count(lambda r: r.get("ret")), n),
		"paid_pi_pct": _pct(count(lambda r: r.get("pe")), n),
		"advance_pct": _pct(count(lambda r: r.get("adv_pe")), n),
		"po_over_50k_pct": _pct(count(lambda r: r["po_total"] > 50000), n),
		"direct_pos": sorted(r["po"] for r in records if r["start"] == "direct"),
		"unmapped_user_docs": sorted(r["so"] for r in records if r.get("so")),  # Sales Orders made by Neha, a user without a lane
		"role_violation_pos": sorted(r["po"] for r in records if r.get("violation") == "role"),
		"approval_bypass_pos": sorted(r["po"] for r in records if r.get("violation") == "bypass"),
		"median_delay_days": {
			"mr_to_po": _median_days(records, "mr", "po"),
			"so_to_po": _median_days(records, "so", "po"),
			"po_to_pr": _median_days(records, "po", "pr"),
			"pr_to_pi": _median_days(records, "pr", "pi"),
			"pi_to_pe": _median_days(records, "pi", "pe"),
		},
		"documents": {
			doctype: sum(1 for r in records if r.get(key))
			for doctype, key in (
				("Material Request", "mr"),
				("Sales Order", "so"),
				("Purchase Order", "po"),
				("Purchase Receipt", "pr"),
				("Purchase Invoice", "pi_final"),
				("Payment Entry", "pe"),
			)
		},
	}


def summarize_o2c(records: list[dict], events: int, p2p_sourced: list[str]) -> dict:
	"""O2C truth: percentages over the generated chains, plus the exact documents behind every planted deviation."""
	n = len(records)
	count = lambda pred: sum(1 for r in records if pred(r))  # noqa: E731
	starts = {k: count(lambda r, k=k: r["start"] == k) for k in ("quotation", "direct")}
	return {
		"chains": n,
		"cases": n + len(p2p_sourced),  # one per Sales Order, the P2P generator's back-to-back orders included
		"orphans": 0,
		"events": events,
		"start_mix_pct": {"Quotation->SO": _pct(starts["quotation"], n), "direct SO": _pct(starts["direct"], n)},
		"starts": starts,
		"sibf_pct": _pct(count(lambda r: r["sibf"]), n),
		"return_pct": _pct(count(lambda r: r.get("ret")), n),
		"paid_si_pct": _pct(count(lambda r: r.get("pe")), n),
		"direct_sos": sorted(r["so"] for r in records if r["start"] == "direct"),
		"sibf_sis": sorted(r["si"] for r in records if r["sibf"]),  # Sales Invoices billed straight from the order (Path exceptions)
		"role_violation_sos": sorted(r["so"] for r in records if r.get("violation") == "role"),  # submitted by Ravi (Purchase lane)
		# Sales Orders the P2P generator made (Neha, no lane): O2C cases too, flagged as unmapped-user Role exceptions
		"p2p_sourced_sos": sorted(p2p_sourced),
		"median_delay_days": {
			"q_to_so": _median_days(records, "q", "so"),
			"so_to_dn": _median_days(records, "so", "dn"),
			"dn_to_si": _median_days(records, "dn", "si"),
			"si_to_pe": _median_days(records, "si", "pe"),
		},
		"documents": {
			doctype: sum(1 for r in records if r.get(key))
			for doctype, key in (("Quotation", "quotation"), ("Sales Order", "so"), ("Delivery Note", "dn"), ("Sales Invoice", "si"), ("Payment Entry", "pe"))
		},
	}


def backfill_case_counts() -> dict:
	"""Add `cases`/`orphans` (same definitions as `summarize`/`summarize_o2c`) to an existing truth file. Run once via bench execute."""
	truth = load()
	for t in truth.get("companies", {}).values():
		t.setdefault("cases", t["chains"])
		t.setdefault("orphans", 0)
		if t.get("o2c"):
			t["o2c"].setdefault("cases", t["o2c"]["chains"] + len(t["o2c"].get("p2p_sourced_sos", [])))
			t["o2c"].setdefault("orphans", 0)
	save(truth)
	return {c: (t["cases"], t.get("o2c", {}).get("cases")) for c, t in truth["companies"].items()}


def backfill_from_documents() -> dict:
	"""Add `direct_pos` and `unmapped_user_docs` to an existing truth file from the demo documents already on the site.

	Same definitions as `summarize`: a direct PO has no Material Request / Sales Order on any item; the unmapped-user
	documents are the company's Sales Orders owned by Neha. Run once: `bench --site S execute flowlane.intel.demo.ground_truth.backfill_from_documents`.
	"""
	from flowlane.intel.demo import masters

	truth = load()
	neha = masters.user_email("Neha")
	for company, t in truth.get("companies", {}).items():
		pos = frappe.get_all("Purchase Order", filters={"company": company, "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0)
		fed = set(frappe.get_all("Purchase Order Item", filters={"parent": ["in", pos or [""]]}, or_filters=[["material_request", "is", "set"], ["sales_order", "is", "set"]], pluck="parent", limit_page_length=0))
		t["direct_pos"] = sorted(set(pos) - fed)
		t["unmapped_user_docs"] = sorted(frappe.get_all("Sales Order", filters={"company": company, "owner": neha, "docstatus": ["!=", 2]}, pluck="name", limit_page_length=0))
	save(truth)
	return {c: {k: len(t[k]) for k in ("direct_pos", "unmapped_user_docs")} for c, t in truth["companies"].items()}


def record_custom_orders(company: str, chains: dict[str, str]) -> dict:
	"""Record a custom app's demo orders (intel_custom_demo): {Sales Order: Material Request its on_submit hook raised}.
	Each order is an O2C case of its own (no quotation, nothing delivered yet); verify expects the SO -> MR links."""
	truth = load()
	truth["companies"][company]["custom_code"] = {"chains": dict(sorted(chains.items()))}
	save(truth)
	return truth["companies"][company]["custom_code"]
