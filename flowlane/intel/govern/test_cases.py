import json

import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.demo.chains import build_p2p_chain
from flowlane.intel.design.testing import TEST_COMPANY, IntelDesignTestCase
from flowlane.intel.govern import cases, checks
from flowlane.intel.govern.links import mine_links

MR, PO, PR, PI, PE = "Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"
USER = "intel-case-test@example.com"
OTHER = "intel-case-other@example.com"


def conn(a, b, kind="Mapper"):
	return {"from": a, "to": b, "kind": kind, "transition": None, "variant": "Standard", "intel_state": None}


def role_rows():
	out = []
	for dt, lane in ((MR, "Stock"), (PO, "Purchase"), (PR, "Stock"), (PI, "Accounts"), (PE, "Accounts")):
		out += [{"lane": lane, "doctype_name": dt, "action": a, "frappe_roles": "", "users": None} for a in ("Create", "Submit", "Cancel")]
	return out


def snapshot(extra_connections=(), rules=()):
	return {
		"cycle": "P2P",
		"company": TEST_COMPANY,
		"steps": [{"step_id": d, "doctype": d, "lane": "x", "name": d, "intel_state": None} for d in (MR, PO, PR, PI, PE)],
		"connections": [conn(MR, PO), conn(PO, PR), conn(PR, PI), conn(PI, PE, "Payment Reference"), *extra_connections],
		"rules": list(rules),
		"roles": role_rows(),
		"gates": [],
	}


def approval_rule(checkable=1):
	return {
		"rule_type": "Approval",
		"machine_checkable": checkable,
		"rule_field": "grand_total",
		"rule_op": ">",
		"rule_value": "50000",
		"approving_lane": "Purchase",
		"plain_text": "Grand Total > 50000",
		"source": "Workflow",
		"step_id": PO,
	}


class CaseTestCase(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.map = self.make_design()
		frappe.db.delete("Intel Signed Pack", {"company": TEST_COMPANY})  # no leaked pack may be in force
		for email in (USER, OTHER):
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}).insert(ignore_permissions=True)
		self.since = add_to_date(now_datetime(), minutes=-1)
		self.addCleanup(frappe.db.rollback)
		self.approval_patch = None

	def make_pack(self, snap=None, effective=None, status="Signed") -> str:
		frappe.flags.intel_pack_write = True
		self.addCleanup(setattr, frappe.flags, "intel_pack_write", None)
		doc = frappe.get_doc(
			{
				"doctype": "Intel Signed Pack",
				"process_map": self.map,
				"cycle": "P2P",
				"company": TEST_COMPANY,
				"version": "1.0",
				"status": status,
				"effective_from": effective or add_to_date(now_datetime(), hours=-1),
				"snapshot": json.dumps(snap or snapshot()),
			}
		).insert(ignore_permissions=True)
		return doc.name

	def chain(self, stages=("mr", "po", "pr", "pi", "pe"), rate=100):
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01", stages=stages, rate=rate)
		mine_links(self.since)
		return chain

	def event(self, doctype, name, event, user=USER, lane=None, ts=None, state=None):
		frappe.get_doc(
			{
				"doctype": "Intel Event",
				"ref_doctype": doctype,
				"ref_name": name,
				"company": TEST_COMPANY,
				"event": event,
				"ts": ts or now_datetime(),
				"user": user,
				"lane": lane,
				"ts_quality": "Exact",
				"source": "System",
				"workflow_state": state,
			}
		).insert(ignore_permissions=True)

	def build(self):
		cases.build_cases("P2P", company=TEST_COMPANY)
		return checks.run_checks("P2P", company=TEST_COMPANY)

	def case_of(self, chain):
		return frappe.get_doc("Intel Case", {"cycle": "P2P", "anchor_doctype": PO, "anchor_name": chain["po"]})

	def exceptions(self, type_=None):
		filters = {"company": TEST_COMPANY, **({"exception_type": type_} if type_ else {})}
		return frappe.get_all("Intel Exception", filters=filters, fields=["name", "exception_type", "ref_name", "status", "justification", "transition", "actual"])


class TestCases(CaseTestCase):
	def test_case_per_anchor_with_chain_docs(self):
		chain = self.chain()
		self.make_pack()
		stats = cases.build_cases("P2P", company=TEST_COMPANY)
		self.assertEqual(stats["cases"], 1)
		case = self.case_of(chain)
		self.assertEqual(case.status, "Measured")
		self.assertIn(f"{MR} > {PO} [Mapper]", case.path_signature)
		self.assertIn(f"{PI} > {PE} [Payment Reference]", case.path_signature)
		self.assertNotIn(f"{PO} > {PI}", case.path_signature)  # shadowed by PO > PR > PI

	def test_case_before_first_pack_unmeasured(self):
		chain = self.chain()
		self.make_pack(effective=add_to_date(now_datetime(), days=1))
		stats = self.build()
		self.assertEqual(self.case_of(chain).status, "Unmeasured")
		self.assertEqual(stats["cases"], 0)
		self.assertFalse(self.exceptions())

	def test_pack_in_force_is_latest_effective(self):
		chain = self.chain()
		old = self.make_pack(effective=add_to_date(now_datetime(), days=-3), status="Superseded")
		new = self.make_pack(effective=add_to_date(now_datetime(), hours=-1))
		self.build()
		self.assertEqual(self.case_of(chain).pack, new)
		self.assertNotEqual(old, new)

	def test_rerun_does_not_duplicate_cases(self):
		self.chain()
		self.make_pack()
		cases.build_cases("P2P", company=TEST_COMPANY)
		again = cases.build_cases("P2P", company=TEST_COMPANY)
		self.assertEqual((again["created"], again["updated"]), (0, 1))


class TestCaseWalk(CaseTestCase):
	def test_shared_payment_does_not_pull_other_chain_into_case(self):
		one = self.chain()
		two = self.chain()
		frappe.get_doc({"doctype": "Intel Doc Link", "from_doctype": PI, "from_name": two["pi"], "to_doctype": PE, "to_name": one["pe"], "company": TEST_COMPANY}).insert(ignore_permissions=True)
		graph = cases.Graph("P2P")
		docs = graph.component((PO, one["po"]))
		self.assertIn((PE, one["pe"]), docs)
		self.assertNotIn((PI, two["pi"]), docs)
		self.assertNotIn((PR, two["pr"]), docs)
		self.assertIn((PE, one["pe"]), graph.component((PO, two["po"])))

	def test_cancelled_and_amended_direct_po_amendment_is_still_new(self):
		first = self.chain(stages=("po",))
		second = self.chain(stages=("po",))
		frappe.db.set_value("Purchase Order", first["po"], "docstatus", 2, update_modified=False)
		frappe.db.set_value("Purchase Order", second["po"], "amended_from", first["po"])
		mine_links(self.since)
		graph = cases.Graph("P2P")
		used = graph.used(graph.component((PO, second["po"])))
		self.assertIn((cases.NEW, PO, "Manual", "", second["po"]), used)
		self.assertFalse([u for u in used if u[0] == cases.NEW and u[4] == first["po"]])  # cancelled: no verdict

	def test_since_does_not_make_orphans_of_anchor_chains(self):
		chain = self.chain(stages=("mr", "po"))
		frappe.db.set_value("Purchase Order", chain["po"], "modified", "2020-01-01 00:00:00", update_modified=False)
		self.make_pack()
		stats = cases.build_cases("P2P", since=self.since, company=TEST_COMPANY)
		self.assertEqual(stats["orphans"], 0)
		self.assertFalse(frappe.db.exists("Intel Case", {"anchor_doctype": MR, "anchor_name": chain["mr"]}))

	def test_pack_in_force_respects_successor_order(self):
		v1 = self.make_pack(effective=add_to_date(now_datetime(), hours=-3), status="Superseded")
		v2 = self.make_pack(effective=add_to_date(now_datetime(), hours=-1))
		frappe.db.set_value("Intel Signed Pack", v2, "previous_pack", v1)
		now = now_datetime()
		self.assertEqual(cases.pack_in_force("P2P", TEST_COMPANY, add_to_date(now, hours=-4)), None)
		self.assertEqual(cases.pack_in_force("P2P", TEST_COMPANY, add_to_date(now, hours=-2)), v1)
		self.assertEqual(cases.pack_in_force("P2P", TEST_COMPANY, now), v2)
		frappe.db.set_value("Intel Signed Pack", v1, "effective_from", add_to_date(now, minutes=-30))  # mis-ordered v1
		self.assertEqual(cases.pack_in_force("P2P", TEST_COMPANY, now), v2)


class TestDirectOnlyLinks(CaseTestCase):
	def test_po_pi_link_only_for_rows_not_billed_through_receipt(self):
		chain = self.chain(stages=("mr", "po", "pr", "pi"))
		pairs = lambda: frappe.db.exists("Intel Doc Link", {"from_name": chain["po"], "to_name": chain["pi"]})  # noqa: E731
		self.assertFalse(pairs())
		frappe.db.set_value("Purchase Invoice Item", {"parent": chain["pi"]}, "purchase_receipt", None)
		mine_links(self.since)
		self.assertTrue(pairs())
		frappe.db.set_value("Purchase Invoice Item", {"parent": chain["pi"]}, "purchase_receipt", chain["pr"])
		stats = mine_links(self.since)
		self.assertFalse(pairs())
		self.assertGreaterEqual(stats["stale"], 1)


class TestAmendedOriginal(CaseTestCase):
	def test_wrong_lane_cancel_on_cancelled_original_is_role_exception(self):
		from flowlane.intel.govern import checks

		current = self.chain(stages=("mr", "po", "pr", "pi"))
		old = self.chain(stages=("mr", "po", "pi"))
		frappe.db.delete("Intel Doc Link", {"to_name": old["pi"]})  # the original hangs on the case only through its amendment
		transition = frappe.db.get_value("Intel Transition", {"from_doctype": PI, "to_doctype": PI, "kind": "Amend"})
		frappe.get_doc({"doctype": "Intel Doc Link", "from_doctype": PI, "from_name": old["pi"], "to_doctype": PI, "to_name": current["pi"], "transition": transition, "company": TEST_COMPANY}).insert(ignore_permissions=True)
		frappe.db.delete("Intel Doc Link", {"from_name": old["po"]})
		self.event(PI, old["pi"], "Cancelled", USER, "Stock")  # Accounts-only action
		self.make_pack()
		self.build()
		roles = [e for e in self.exceptions("Role") if e.ref_name == old["pi"]]
		self.assertEqual(len(roles), 1)
		self.assertIn(old["pi"], [d[1] for d in cases.Graph("P2P").component((PO, current["po"]))])


class TestLaneHashIgnoresApprovalState(CaseTestCase):
	def test_approval_state_not_in_lane_hashes(self):
		from flowlane.intel.signoff.snapshot import content_hash, lane_hashes

		a = {**snapshot(rules=[approval_rule()]), "gaps": [], "scope": []}
		b = {**snapshot(rules=[{**approval_rule(), "approval_state": "Approved"}]), "gaps": [], "scope": []}
		self.assertEqual(lane_hashes(a), lane_hashes(b))
		self.assertNotEqual(content_hash(a), content_hash(b))


class TestSharedMembers(CaseTestCase):
	"""Payment Entry (and Sales Order) belong to both cycles: each document must land in exactly one cycle's cases."""

	def test_customer_and_supplier_payments_land_in_one_cycle_each(self):
		from flowlane.intel.demo import chains

		supplier = self.chain()
		customer = chains.ensure_customer("_Test Intel Shared Customer")
		so = chains.make_sales_order(TEST_COMPANY, customer, chains.ensure_item(), 2, 100, "2026-11-01")
		si = chains.make_sales_invoice("Sales Order", so, "2026-11-02")
		receipt = chains.make_payment("Sales Invoice", si, "2026-11-03")
		mine_links(self.since)
		for cycle in ("P2P", "O2C"):
			cases.build_cases(cycle, company=TEST_COMPANY)
		self.assertEqual(self.cycles_of((PE, supplier["pe"])), ["P2P"])
		self.assertEqual(self.cycles_of((PE, receipt)), ["O2C"])
		self.assertEqual(self.cycles_of(("Sales Order", so)), ["O2C"])  # a stand-alone Sales Order is not a P2P orphan
		orphans = frappe.get_all("Intel Case", filters={"company": TEST_COMPANY, "anchor_doctype": ["in", [PE, "Sales Invoice"]]}, pluck="name")
		self.assertFalse(orphans)

	def test_full_run_removes_cases_it_no_longer_produces(self):
		chain = self.chain()
		self.make_pack()
		stale = frappe.get_doc({"doctype": "Intel Case", "cycle": "P2P", "company": TEST_COMPANY, "anchor_doctype": PE, "anchor_name": chain["pe"], "fingerprint": "stale-test"}).insert(ignore_permissions=True)
		stats = cases.build_cases("P2P", company=TEST_COMPANY)
		self.assertEqual(stats["removed"], 1)
		self.assertFalse(frappe.db.exists("Intel Case", stale.name))

	def cycles_of(self, node) -> list:
		found = []
		for case in frappe.get_all("Intel Case", filters={"company": TEST_COMPANY}, fields=["cycle", "anchor_doctype", "anchor_name"]):
			graph = self.graphs.setdefault(case.cycle, cases.Graph(case.cycle))
			if node in graph.component((case.anchor_doctype, case.anchor_name)):
				found.append(case.cycle)
		return sorted(found)

	def setUp(self):
		super().setUp()
		self.graphs = {}


class SubtypeCaseTestCase(CaseTestCase):
	"""Test-only manufacturing cycle ZTMFG (Work Order anchor, Stock Entry·Material Transfer for Manufacture and
	Stock Entry·Manufacture nodes); documents are bare rows, links are inserted directly. Everything rolls back."""

	def setUp(self):
		super().setUp()
		from flowlane.intel import test_nodes as tn

		self.tn = tn
		self.wo_se = tn.make_mfg_cycle()
		self.se_se = frappe.db.get_value("Intel Transition", {"from_doctype": tn.SE, "to_doctype": tn.SE, "kind": "Mapper"})

	def mfg_chain(self, purposes=("Material Transfer for Manufacture", "Manufacture"), base=None):
		tn = self.tn
		wo = tn.raw_doc(tn.WO, TEST_COMPANY)
		ses = [tn.raw_doc(tn.SE, TEST_COMPANY, purpose=p, work_order=wo) for p in purposes]
		self.link(tn.WO, wo, tn.SE, ses[0], self.wo_se)
		for a, b in zip(ses, ses[1:]):
			self.link(tn.SE, a, tn.SE, b, self.se_se)
		base = base or add_to_date(now_datetime(), hours=-10)
		for i, (doctype, name) in enumerate([(tn.WO, wo)] + [(tn.SE, s) for s in ses]):
			self.event(doctype, name, "Created", ts=add_to_date(base, hours=2 * i))
			self.event(doctype, name, "Submitted", ts=add_to_date(base, hours=2 * i + 1))
		return {"wo": wo, "ses": ses}

	def link(self, from_dt, from_name, to_dt, to_name, transition):
		frappe.get_doc(
			{"doctype": "Intel Doc Link", "from_doctype": from_dt, "from_name": from_name, "to_doctype": to_dt, "to_name": to_name, "transition": transition, "company": TEST_COMPANY}
		).insert(ignore_permissions=True)

	def mfg_snapshot(self, connections=None):
		tn = self.tn
		steps = [
			{"step_id": tn.WO, "doctype": tn.WO, "lane": "Manufacturing", "name": tn.WO, "intel_state": None},
			{"step_id": tn.SE_MTFM, "doctype": tn.SE, "subtype": tn.MTFM, "lane": "Stock", "name": "x", "intel_state": None},
			{"step_id": tn.SE_MFG, "doctype": tn.SE, "subtype": tn.MANUFACTURE, "lane": "Manufacturing", "name": "y", "intel_state": None},
		]
		default = [{**conn(tn.WO, tn.SE_MTFM), "label": None}, {**conn(tn.SE_MTFM, tn.SE_MFG), "label": None}]
		return {"cycle": tn.MFG, "company": TEST_COMPANY, "steps": steps, "connections": default if connections is None else connections, "rules": [], "roles": [], "gates": [], "gaps": [], "scope": []}

	def make_mfg_pack(self, snap=None) -> str:
		frappe.flags.intel_pack_write = True
		self.addCleanup(setattr, frappe.flags, "intel_pack_write", None)
		return frappe.get_doc(
			{
				"doctype": "Intel Signed Pack",
				"process_map": self.map,
				"cycle": self.tn.MFG,
				"company": TEST_COMPANY,
				"version": "1.0",
				"status": "Signed",
				"effective_from": add_to_date(now_datetime(), days=-30),
				"snapshot": json.dumps(snap or self.mfg_snapshot()),
			}
		).insert(ignore_permissions=True).name

	def mfg_case(self, chain):
		return frappe.get_doc("Intel Case", {"cycle": self.tn.MFG, "anchor_doctype": self.tn.WO, "anchor_name": chain["wo"]})


class TestSubtypeCases(SubtypeCaseTestCase):
	def test_two_subtypes_one_chain(self):
		tn = self.tn
		chain = self.mfg_chain()
		repack = tn.raw_doc(tn.SE, TEST_COMPANY, purpose="Repack")  # unlisted sub-type: never a member
		self.link(tn.SE, chain["ses"][1], tn.SE, repack, self.se_se)
		self.make_mfg_pack()
		cases.build_cases(tn.MFG, company=TEST_COMPANY)
		case = self.mfg_case(chain)
		graph = cases.Graph(tn.MFG)
		docs = graph.component((tn.WO, chain["wo"]))
		self.assertEqual(sorted(n for _, n in docs), sorted([chain["wo"], *chain["ses"]]))
		self.assertEqual([graph.node(d) for d in docs if d[0] == tn.SE], [tn.SE_MTFM if d[1] == chain["ses"][0] else tn.SE_MFG for d in docs if d[0] == tn.SE])
		used = {(a, b, k) for a, b, k, *_ in graph.used(docs)}
		self.assertEqual(used, {(cases.NEW, tn.WO, "Manual"), (tn.WO, tn.SE_MTFM, "Mapper"), (tn.SE_MTFM, tn.SE_MFG, "Mapper")})
		self.assertIn("Stock Entry · Material Transfer for Manufacture > Stock Entry · Manufacture [Mapper]", case.path_signature)
		checks.run_checks(tn.MFG, company=TEST_COMPANY)
		case.reload()
		self.assertTrue(case.path_ok, case.deviations)

	def test_subtype_stats_per_node(self):
		from flowlane.intel.govern import report
		from flowlane.intel.govern.stats import compute_stats

		tn = self.tn
		self.mfg_chain()
		pack = self.make_mfg_pack()
		cases.build_cases(tn.MFG, company=TEST_COMPANY)
		compute_stats(tn.MFG, TEST_COMPANY)
		edges = frappe.get_all("Intel Edge Stat", filters={"cycle": tn.MFG, "company": TEST_COMPANY}, fields=["from_doctype", "from_subtype", "to_doctype", "to_subtype", "count", "median_hours"])
		got = {(e.from_doctype, e.from_subtype, e.to_doctype, e.to_subtype): (e.count, e.median_hours) for e in edges}
		self.assertEqual(got, {(tn.WO, None, tn.SE, tn.MTFM): (1, 1.0), (tn.SE, tn.MTFM, tn.SE, tn.MANUFACTURE): (1, 1.0)})
		node_rows = frappe.db.get_all("Intel Node Stat", filters={"cycle": tn.MFG, "company": TEST_COMPANY}, fields=["doctype", "subtype", "count"])
		self.assertEqual(sorted((r.doctype, r.subtype or "", r.count) for r in node_rows), [(tn.SE, tn.MANUFACTURE, 1), (tn.SE, tn.MTFM, 1), (tn.WO, "", 1)])
		edge_stats, node_stats = report.stat_rows(pack, TEST_COMPANY, cycle=tn.MFG)
		graph, deviations = report.governance_graph(self.mfg_snapshot(), edge_stats, node_stats, [])
		by_ends = {(e["from"], e["to"]): e for e in graph["edges"]}
		self.assertEqual(by_ends[(tn.SE_MTFM, tn.SE_MFG)]["count"], 1)
		self.assertEqual(by_ends[(tn.WO, tn.SE_MTFM)]["usage"], "used")
		stat = {n["id"]: n["stat"] for n in graph["nodes"]}
		self.assertEqual(stat[tn.SE_MFG]["count"], 1)
		self.assertEqual(deviations, [])

	def test_documents_of_plain_catch_all_node_exclude_listed_subtypes(self):
		from flowlane.intel.api import govern

		tn = self.tn
		cycle = frappe.get_doc("Intel Cycle", tn.MFG)
		cycle.append("members", {"member_doctype": tn.SE, "default_lane_hint": "Stock"})  # catch-all for unlisted purposes
		cycle.save(ignore_permissions=True)
		chain = self.mfg_chain()
		repack = tn.raw_doc(tn.SE, TEST_COMPANY, purpose="Repack")
		self.link(tn.WO, chain["wo"], tn.SE, repack, self.wo_se)
		for name, purpose in ((chain["ses"][0], tn.MTFM), (repack, "Repack")):  # what the miner stores
			frappe.db.set_value("Intel Doc Link", {"to_name": name}, "to_subtype", None if purpose == "Repack" else purpose)
		pack = self.make_mfg_pack()
		to_names = lambda to: [r["to_name"] for r in govern.get_documents(pack, tn.WO, to)["rows"]]  # noqa: E731
		self.assertEqual(to_names(tn.SE), [repack])
		self.assertEqual(to_names(tn.SE_MTFM), [chain["ses"][0]])
