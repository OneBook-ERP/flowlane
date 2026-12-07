"""Requirement register demo (Plan 11): client codes, a senior consultant, a curated register for Demo Trading Co P2P
and O2C and Demo Retail Co O2C, and two-step packs (A, then B) for Trading P2P and O2C.

    bench --site intel.localhost execute flowlane.intel.demo.register_demo.setup
    bench --site intel.localhost execute flowlane.intel.demo.register_demo.teardown

Idempotent: requirements are matched by story, context and decisions by text, and a stage is only re-signed when the
design no longer rebuilds to its current signed pack. Packs are effective now (never back-dated): Trading P2P and O2C
get a new stage-A version, which governance measures from now on; the superseded pack keeps its cases (R78).
"""

import frappe

from flowlane.intel.api import design as design_api
from flowlane.intel.api import pack as pack_api
from flowlane.intel.api import register as api
from flowlane.intel.demo.masters import _insert_user, user_email
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register.requirement import GAP, PURGE_FLAG, REQUIREMENT, SENIOR_ROLE
from flowlane.intel.signoff import pack as pack_module
from flowlane.intel.signoff import stages

TRADING, RETAIL = "Demo Trading Co", "Demo Retail Co"
CODES = {TRADING: "DTC", RETAIL: "DRC"}
SENIOR = "Nisha"
JS_REASON = "Demo: step JavaScript reviewed by hand"

# (step DocType | None, story, moscow, disposition, extra, [elements]); element = (title, fix_type, extra)
P2P = [
	("Purchase Order", "As a buyer I want to raise a PO from an approved material request so that requests and orders stay linked", "Must", "Fit", {}, []),
	("Purchase Invoice", "As an accountant I want to match each supplier invoice to its PO and receipt so that we only pay for what arrived", "Must", "Fit", {}, []),
	("Purchase Order", "As a finance controller I want each PO marked capex or opex so that asset purchases are visible", "Must", "Config", {"solution_note": "Capital expenditure tick on the PO"},
	 [("Capital expenditure flag on the PO", "C3", {"solution_note": "Custom field custom_capex", "needs": ["new_field"]})]),
	("Purchase Order", "As a finance controller I want every capex PO to carry a budget code so that spend is traced to its budget", "Must", "Config", {"solution_note": "Budget code, mandatory on capex POs"},
	 [("Budget code on capex POs", "C3", {"solution_note": "Custom field custom_budget_code, mandatory when capex", "needs": ["new_field", "field_mandatory"]})]),
	("Purchase Order", "As a store keeper I want the Required By date filled on capex POs so that receipts can be planned", "Should", "Config", {},
	 [("Required By mandatory on capex POs", "C2", {"solution_note": "Property setter on schedule_date", "needs": ["field_mandatory"]})]),
	("Purchase Order", "As a purchase manager I want to approve POs before they are sent so that no order leaves unreviewed", "Must", "Config", {},
	 [("PO approval workflow", "C4", {"solution_note": "Workflow PO Approval", "needs": ["approval"]})]),
	("Purchase Order", "As a finance controller I want the capex budget code printed on the PO so that suppliers quote it on invoices", "Should", "Config", {},
	 [("Capex block on the PO print", "C6", {"solution_note": "Print format section", "needs": ["print"]})]),
	("Purchase Order", "As a CFO I want a monthly capex spend report by budget code so that overspend is seen early", "Could", "Config", {},
	 [("Capex spend report", "C7", {"solution_note": "Report builder report", "needs": ["report"]})]),
	("Purchase Order", "As a finance controller I want a capex PO blocked when it exceeds the remaining budget so that budgets hold", "Must", "Gap", {"business_reason": "Board policy: no capex above budget"},
	 [("Capex budget check on submit", "X2", {"solution_note": "Server script on PO submit", "needs": ["validation"]}),
	  ("Budget owner notified of a blocked capex PO", "C5", {"solution_note": "Notification", "needs": ["alert"]})]),
	("Purchase Order", "As a buyer I want submitted POs pushed to the supplier portal so that suppliers confirm without email", "Must", "Gap", {"business_reason": "Top 20 suppliers confirm only on their portal"},
	 [("Supplier portal sync", "I2", {"solution_note": "Custom API to the supplier portal", "business_reason": "Top 20 suppliers confirm only on their portal", "needs": ["integration_custom"]})]),
	(None, "As a purchase manager I want a supplier scorecard so that we review suppliers each quarter", "Could", "Parked", {}, []),
	("Purchase Order", "As a department head I want department-wise PO numbering so that each department sees its own series", "Should", "Rejected", {"reject_reason": "Naming series already cover it"}, []),
]
O2C = [
	("Sales Order", "As a sales manager I want orders above the credit limit approved so that credit risk is controlled", "Must", "Config", {},
	 [("Credit-limit approval workflow", "C4", {"solution_note": "Workflow on Sales Order", "needs": ["approval"]})]),
	("Sales Invoice", "As an accountant I want e-invoices generated from the sales invoice so that GST rules are met", "Must", "Config", {},
	 [("E-invoice via India Compliance", "M1", {"solution_note": "india_compliance app", "needs": ["marketplace"]})]),
	("Delivery Note", "As a store keeper I want our own delivery note print so that drivers carry the right details", "Should", "Config", {},
	 [("Delivery note print format", "C6", {"solution_note": "Print format", "needs": ["print"]})]),
	("Sales Order", "As a planner I want a material request raised automatically from each sales order so that stock is ordered in time", "Must", "Gap", {"business_reason": "Made-to-order lines need stock ordered the same day"},
	 [("Auto material request from Sales Order", "X3", {"solution_note": "intel_custom_demo app hook", "business_reason": "Made-to-order lines need stock ordered the same day", "needs": ["cross_doc_automation"]})]),
	(None, "As a customer I want a portal to see my orders so that I need not call sales", "Could", "Parked", {}, []),
	("Sales Order", "As a salesperson I want to raise a sales order from a quotation so that prices carry over", "Must", "Fit", {}, []),
	("Sales Order", "As a salesperson I want to edit a submitted order so that late changes are quick", "Won't", "Rejected", {"reject_reason": "Amend a cancelled order instead: the audit trail stays"}, []),
	("Sales Invoice", "As an accountant I want the invoice raised from the delivery note so that we bill what shipped", "Must", "Fit", {}, []),
]
RETAIL_O2C = [
	("Sales Order", "As a store manager I want to record a sales order from the counter so that walk-in orders are tracked", "Must", "Fit", {}, []),
	("Sales Invoice", "As a cashier I want a short invoice print so that receipts fit the counter printer", "Should", "Config", {},
	 [("Counter receipt print format", "C6", {"solution_note": "Print format", "needs": ["print"]})]),
	(None, "As a store manager I want loyalty points on invoices so that repeat buyers are rewarded", "Could", "Parked", {}, []),
]
CONTEXT = [
	("Why", "Capex buying bypasses budget control: asset purchases are raised as ordinary POs", None),
	("Outcome", "PO cycle time from approved request to sent PO", "≤ 2 days"),
	("Outcome", "Capex POs carrying a budget code", "100 %"),
	("Outcome", "Stock purchase invoices paid after a 3-way match", "100 %"),
	("Pain point", "Budget overruns are found at month end, after the money is committed", None),
	("Pain point", "Suppliers confirm orders by email and the confirmations get lost", None),
]
DECISIONS = [
	("Decision", "Department-wise PO numbering is covered by naming series: no custom numbering", "2026-12-01"),
	("Risk", "Supplier portal API is not documented yet: the I2 estimate may grow", "2026-12-02"),
]
# legacy gaps migrated from the gap list (R69): curated, not re-created
CURATE = {"GRN print format": ("Should", "Config"), "Supplier rating report": ("Could", "Config")}


def setup(commit: bool = True) -> dict:
	frappe.set_user("Administrator")
	_codes()
	senior = _senior()
	out = {"codes": CODES, "senior": senior}
	maps = {key: _map(cycle, company) for key, (cycle, company) in {"tp2p": ("P2P", TRADING), "to2c": ("O2C", TRADING), "ro2c": ("O2C", RETAIL)}.items()}
	out["requirements"] = {
		"Trading P2P": _register(maps["tp2p"], P2P),
		"Trading O2C": _register(maps["to2c"], O2C),
		"Retail O2C": _register(maps["ro2c"], RETAIL_O2C),
	}
	_curate_legacy(maps["tp2p"])
	_context(maps["tp2p"])
	_decisions(maps["tp2p"])
	frappe.set_user(senior)
	out["approved"] = [_approve(m) for m in (maps["tp2p"], maps["to2c"])]
	frappe.set_user("Administrator")
	out["packs"] = {}
	for key in ("tp2p", "to2c"):
		out["packs"][key] = {"A": _sign(maps[key], "A"), "B": _sign(maps[key], "B")}
	if commit:
		frappe.db.commit()  # nosemgrep: demo data is committed on purpose
	return out


def _codes() -> None:
	settings = frappe.get_single("Intel Settings")
	have = {r.company for r in settings.client_codes}
	missing = [c for c in CODES if c not in have]
	for company in missing:
		settings.append("client_codes", {"company": company, "client_code": CODES[company]})
	if missing:
		settings.save(ignore_permissions=True)


def _senior() -> str:
	email = user_email(SENIOR)
	roles = (SENIOR_ROLE, "Intel Consultant")
	if not frappe.db.exists("User", email):
		_insert_user(email, SENIOR, roles)
	elif set(roles) - set(frappe.get_roles(email)):
		frappe.get_doc("User", email).add_roles(*roles)
	return email


def _map(cycle: str, company: str) -> str:
	m = frappe.db.get_value("Flowlane Process Map", {"intel_cycle": cycle, "intel_company": company, "intel_role": ["is", "set"], "intel_archived": 0}, "name")
	if not m:
		frappe.throw(f"No {cycle} design for {company}: run the demo generator first")
	return m


def _step(map: str, doctype: str | None) -> str | None:
	if not doctype:
		return None
	return frappe.db.get_value("Flowlane Map Step", {"process_map": map, "erpnext_doctype": doctype}, "name", order_by="sequence asc")


def _register(map: str, rows: list) -> list[str]:
	out = []
	for doctype, story, moscow, disposition, extra, elements in rows:
		name = frappe.db.get_value(REQUIREMENT, {"process_map": map, "story": story})
		if not name:
			step = _step(map, doctype)
			name = api.save_requirement({"process_map": map, "map_step": step, "story": story, "moscow": moscow, "disposition": disposition, **extra})["name"]
			for title, fix_type, el in elements:
				api.save_gap_element({"requirement": name, "title": title, "fix_type": fix_type, **el})
		out.append(name)
	return out


def _curate_legacy(map: str) -> None:
	for story, (moscow, disposition) in CURATE.items():
		name = frappe.db.get_value(REQUIREMENT, {"process_map": map, "story": story, "source": "Migrated"})
		if name and frappe.db.get_value(REQUIREMENT, name, "disposition") != disposition:
			api.save_requirement({"name": name, "moscow": moscow, "disposition": disposition})


def _context(map: str) -> None:
	for i, (kind, text, measure) in enumerate(CONTEXT, 1):
		if not frappe.db.exists("Intel Context Item", {"process_map": map, "text": text}):
			design_api._save("context", {"process_map": map, "kind": kind, "text": text, "measure": measure, "sequence": i})


def _decisions(map: str) -> None:
	for kind, text, on in DECISIONS:
		if not frappe.db.exists("Intel Decision", {"process_map": map, "text": text}):
			design_api._save("decision", {"process_map": map, "kind": kind, "text": text, "decided_on": on, "status": "Open"})


def _approve(map: str) -> list[str]:
	pending = frappe.get_all(
		GAP,
		filters={"process_map": map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"], "approval_status": ["!=", "Approved"]},
		pluck="gap_id",
		order_by="gap_id asc",
	)
	for gap_id in pending:
		api.approve_gap(gap_id, "Approve", "Demo: fix type reviewed")
	return pending


def _sign(map: str, stage: str) -> dict:
	"""Sign `stage` unless the design still rebuilds to its current signed pack of that stage."""
	current = stages.current_a_pack(map) if stage == "A" else _current_b(map)
	if current:
		return {"pack": current, "note": "already signed"}
	scopes = pack_api.prepare_submit(map, stage)["scopes"]
	sigs = [{"scope": s, "user": "Administrator", "designation": "Demo approver"} for s in scopes]
	try:
		pack = pack_module.submit_for_review(map, sigs, stage=stage)
	except frappe.ValidationError:
		if stage != "A":
			raise
		frappe.clear_messages()
		pack = pack_module.submit_for_review(map, sigs, js_unread_reason=JS_REASON, stage=stage)
	for scope in frappe.get_all("Intel Signatory", filters={"parent": pack, "parenttype": pack_module.PACK, "status": "Pending"}, pluck="scope"):
		pack_module.act(pack, scope, "Approve", "Demo data: approved by Administrator")
	return {"pack": pack, "version": frappe.db.get_value(pack_module.PACK, pack, "version"), "status": frappe.db.get_value(pack_module.PACK, pack, "status")}


def _current_b(map: str) -> str | None:
	import json

	from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, rebuild_args

	b = frappe.get_all(pack_module.PACK, filters={"process_map": map, "status": "Signed", "stage": "B"}, fields=["name", "snapshot", "content_hash"], order_by="creation desc", limit=1)
	if not b or b[0].snapshot is None:
		return None
	stored = json.loads(b[0].snapshot)
	if stored.get("base_hash") != stages.current_a_hash(map):
		return None
	return b[0].name if content_hash(build_snapshot(map, **rebuild_args(stored))) == b[0].content_hash else None


def teardown(commit: bool = True) -> dict:
	"""Remove the demo's register content that no B pack signed or has in review; packs are never removed."""
	import json

	frappe.set_user("Administrator")
	removed = {"requirements": 0, "elements": 0, "context": 0, "decisions": 0}
	maps = [_map(c, co) for c, co in (("P2P", TRADING), ("O2C", TRADING), ("O2C", RETAIL))]
	signed = set()
	for snap in frappe.get_all(pack_module.PACK, filters={"process_map": ["in", maps], "stage": "B", "status": ["in", ["Signed", "In Review", "Superseded"]]}, pluck="snapshot"):
		signed |= {r["req_id"] for r in json.loads(snap).get("requirements", [])}
	stories = {row[1] for row in P2P + O2C + RETAIL_O2C}
	previous = frappe.flags.get(PURGE_FLAG)
	frappe.flags[PURGE_FLAG] = True
	try:
		with intel_write():
			for name in frappe.get_all(REQUIREMENT, filters={"process_map": ["in", maps], "source": "Consultant", "story": ["in", list(stories)]}, pluck="name"):
				if name in signed:
					continue
				for el in frappe.get_all(GAP, filters={"requirement": name}, pluck="name"):
					frappe.delete_doc(GAP, el, ignore_permissions=True, force=True)
					removed["elements"] += 1
				frappe.delete_doc(REQUIREMENT, name, ignore_permissions=True, force=True)
				removed["requirements"] += 1
			a_signed = frappe.db.exists(pack_module.PACK, {"process_map": ["in", maps], "stage": "A", "status": "Signed"})
			if not signed and not a_signed:  # §1 is in every signed A: removing it would make that A stale
				for doctype, key, texts in (("Intel Context Item", "context", [c[1] for c in CONTEXT]), ("Intel Decision", "decisions", [d[1] for d in DECISIONS])):
					for name in frappe.get_all(doctype, filters={"process_map": ["in", maps], "text": ["in", texts]}, pluck="name"):
						frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
						removed[key] += 1
	finally:
		frappe.flags[PURGE_FLAG] = previous
	if commit:
		frappe.db.commit()  # nosemgrep: demo data
	return removed
