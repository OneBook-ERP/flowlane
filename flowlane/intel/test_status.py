"""E3 status-based steps: status nodes, walks from the status change log, cases, checks, company (Plan 9 Task 1)."""

from datetime import datetime, timedelta

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel import nodes, status
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company
from flowlane.intel.govern import cases, checks
from flowlane.intel.graph.cycle_graph import build_cycle_graph

CYCLE = "_TSTAT"
LEAD, DEAL = "CRM Lead", "CRM Deal"
LOG = "CRM Status Change Log"
SELLER = "intel-status-seller@example.com"
CLERK = "intel-status-clerk@example.com"
T0 = datetime(2026, 7, 1, 10, 0)


def at(days: float) -> datetime:
	return T0 + timedelta(days=days)


def make_doc(doctype: str, walk: list, owner: str = SELLER, current: str | None = None, **fields) -> str:
	"""Insert a CRM document and replace its log with `walk` = [(status, ts, user)]; `current` overrides the status."""
	values = {"first_name": "Intel", "last_name": "Status"} if doctype == LEAD else {}
	doc = frappe.get_doc({"doctype": doctype, "status": walk[0][0], **values, **fields})
	doc.flags.ignore_permissions = True
	doc.insert()
	frappe.db.delete(LOG, {"parent": doc.name, "parenttype": doctype})
	for i, (st, ts, _user) in enumerate(walk):
		nxt = walk[i + 1] if i + 1 < len(walk) else (None, None, None)
		row = frappe.get_doc(
			{
				"doctype": LOG,
				"parent": doc.name,
				"parenttype": doctype,
				"parentfield": "status_change_log",
				"idx": i + 1,
				"from": st,
				"from_date": ts,
				"to": nxt[0],
				"to_date": nxt[1],
				"log_owner": nxt[2] or owner,
			}
		)
		row.name = frappe.generate_hash(length=10)
		row.db_insert()
	owner_field = nodes.COMPANY_OWNER_FIELDS[doctype]
	frappe.db.set_value(
		doctype, doc.name, {"status": current or walk[-1][0], "creation": walk[0][1], "modified": walk[-1][1], "owner": owner, owner_field: owner}, update_modified=False
	)
	return doc.name


def node(doctype: str, st: str) -> str:
	return nodes.node_id(doctype, st)


def snapshot(connections: list, roles: list = ()) -> dict:
	steps = {c[0] for c in connections} | {c[1] for c in connections}
	return {
		"steps": [{"step_id": s, "doctype": None if s == "START" else nodes.split(s)[0], "subtype": nodes.split(s)[1], "intel_state": None} for s in steps],
		"connections": [{"from": a, "to": b, "kind": k} for a, b, k in connections],
		"rules": [],
		"roles": list(roles),
	}


class StatusTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		ensure_test_company()
		for email in (SELLER, CLERK):
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}).insert(ignore_permissions=True)
		frappe.defaults.set_user_default("company", TEST_COMPANY, SELLER)
		frappe.defaults.set_user_default("company", TEST_COMPANY, CLERK)
		if not frappe.db.exists("Intel Cycle", CYCLE):
			frappe.get_doc(
				{
					"doctype": "Intel Cycle",
					"cycle_name": CYCLE,
					"title": "Status test",
					"anchor_doctype": DEAL,
					"members": [
						{"member_doctype": LEAD, "default_lane_hint": "Sales", "is_start": 1, "discriminator_field": "status", "status_flow": 1},
						{"member_doctype": DEAL, "default_lane_hint": "Sales", "discriminator_field": "status", "status_flow": 1},
					],
				}
			).insert(ignore_permissions=True)
		self.transition = self._header_link()
		self._status_transition()
		frappe.get_doc({"doctype": "Intel User Lane", "user": SELLER, "lane": "Sales", "company": TEST_COMPANY, "valid_from": "2026-01-01"}).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")

	def _header_link(self) -> str:
		name = "_tstat_lead_deal"
		if not frappe.db.exists("Intel Transition", name):
			frappe.get_doc(
				{"doctype": "Intel Transition", "fingerprint": name, "from_doctype": LEAD, "to_doctype": DEAL, "kind": "Header Link", "method": "test", "active": 1}
			).insert(ignore_permissions=True)
		return name

	def _status_transition(self) -> None:
		"""The extractor adds it once a real cycle lists CRM Deal as a status flow; before that the test adds its own."""
		if not frappe.db.exists("Intel Transition", {"kind": "Status Change", "from_doctype": DEAL, "active": 1}):
			frappe.get_doc(
				{"doctype": "Intel Transition", "fingerprint": "_tstat_status", "from_doctype": DEAL, "to_doctype": DEAL, "kind": "Status Change", "method": "statuslog:test", "active": 1}
			).insert(ignore_permissions=True)

	def link(self, lead: str, deal: str) -> None:
		"""As the miner writes it: company = the deal owner's company (R48)."""
		frappe.get_doc(
			{"doctype": "Intel Doc Link", "from_doctype": LEAD, "from_name": lead, "to_doctype": DEAL, "to_name": deal, "transition": self.transition, "company": TEST_COMPANY, "fingerprint": frappe.generate_hash()}
		).insert(ignore_permissions=True)

	def deal_case(self, deal: str) -> cases.CaseCtx:
		graph = cases.Graph(CYCLE)
		return cases._ctx(graph, {"company": TEST_COMPANY}, (DEAL, deal), graph.component((DEAL, deal)))

	# ------------------------------------------------------------ nodes and walks

	def test_status_nodes_from_records(self):
		entries = [e for e in nodes.NodeIndex(CYCLE).member_nodes() if e["doctype"] == DEAL]
		expected = [s.name for s in status.statuses(DEAL)]
		self.assertEqual([e["subtype"] for e in entries], expected)
		self.assertEqual(expected[0], "Qualification")
		won = next(e for e in entries if e["subtype"] == "Won")
		self.assertTrue(won["is_end"])
		self.assertEqual(won["status"]["type"], "Won")
		self.assertTrue(entries[0]["is_start"])
		graph = build_cycle_graph(CYCLE)
		self.assertIn(node(DEAL, "Proposal/Quotation"), {n["id"] for n in graph["nodes"]})
		self.assertEqual(next(n for n in graph["nodes"] if n["id"] == node(DEAL, "Won"))["label"], "CRM Deal · Won")
		self.assertNotIn(DEAL, nodes.discriminator_fields())  # mining stores no status sub-type

	def test_walk_from_log(self):
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Demo/Making", at(2), SELLER), ("Proposal/Quotation", at(5), CLERK)])
		visits = status.walks(DEAL, [deal])[deal]
		self.assertEqual([v.status for v in visits], ["Qualification", "Demo/Making", "Proposal/Quotation"])
		self.assertEqual([v.user for v in visits], [SELLER, SELLER, CLERK])
		self.assertTrue(all(v.logged for v in visits))
		self.assertEqual(status.at(visits, at(3)), "Demo/Making")
		used = self.deal_case(deal).used
		self.assertIn((nodes.NEW, node(DEAL, "Qualification"), "Manual", "", deal), used)
		self.assertIn((node(DEAL, "Demo/Making"), node(DEAL, "Proposal/Quotation"), "Status Change", deal, deal), used)

	def test_unlogged_final_move(self):
		lead = make_doc(LEAD, [("New", at(0), SELLER), ("Contacted", at(1), SELLER)], current="Qualified")  # convert_to_deal's db_set
		visits = status.walks(LEAD, [lead])[lead]
		self.assertEqual([(v.status, v.logged) for v in visits], [("New", True), ("Contacted", True), ("Qualified", False)])
		deal = make_doc(DEAL, [("Qualification", at(2), SELLER)])
		self.link(lead, deal)
		ctx = self.deal_case(deal)
		self.assertIn((node(LEAD, "Contacted"), node(LEAD, "Qualified"), "Status Change", lead, lead), ctx.used)
		roles = [{"doctype_name": LEAD, "action": "Status Change", "lane": "Sales"}]
		self.assertEqual(checks.check_roles(ctx, snapshot([], roles)), [])
		self.assertTrue(any("without a status log row" in n for n in ctx.notes))
		designed = [("START", node(LEAD, "New"), "Manual"), (node(LEAD, "New"), node(LEAD, "Contacted"), "Status Change"), (node(LEAD, "Contacted"), node(DEAL, "Qualification"), "Header Link")]
		paths = checks.check_paths(ctx, snapshot(designed))
		self.assertEqual([e["transition"] for e in paths], ["CRM Lead · Contacted -> CRM Lead · Qualified (Status Change)"])

	def test_link_nodes_at_conversion(self):
		lead = make_doc(LEAD, [("New", at(0), SELLER), ("Contacted", at(1), SELLER), ("Qualified", at(3), SELLER), ("Converted", at(4.5), SELLER)])
		deal = make_doc(DEAL, [("Proposal/Quotation", at(4), SELLER)])
		self.link(lead, deal)
		graph = cases.Graph(CYCLE)
		self.assertEqual(graph.link_nodes((LEAD, lead), (DEAL, deal)), (node(LEAD, "Qualified"), node(DEAL, "Proposal/Quotation")))
		used = self.deal_case(deal).used
		self.assertIn((node(LEAD, "Qualified"), node(DEAL, "Proposal/Quotation"), "Header Link", lead, deal), used)
		self.assertNotIn((nodes.NEW, node(DEAL, "Proposal/Quotation"), "Manual", "", deal), used)  # born from the lead

	def test_skipped_stages_path_exception(self):
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Demo/Making", at(1), SELLER), ("Won", at(3), SELLER)])
		ladder = ["Qualification", "Demo/Making", "Proposal/Quotation", "Negotiation", "Ready to Close", "Won"]
		designed = [("START", node(DEAL, "Qualification"), "Manual")] + [(node(DEAL, a), node(DEAL, b), "Status Change") for a, b in zip(ladder, ladder[1:], strict=False)]
		out = checks.check_paths(self.deal_case(deal), snapshot(designed))
		self.assertEqual(len(out), 1)
		self.assertEqual((out[0]["ref_name"], out[0]["transition"]), (deal, "CRM Deal · Demo/Making -> CRM Deal · Won (Status Change)"))

	def test_back_move_is_edge(self):
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Negotiation", at(1), SELLER), ("Proposal/Quotation", at(2), SELLER), ("Negotiation", at(3), SELLER)])
		used = self.deal_case(deal).used
		back = (node(DEAL, "Negotiation"), node(DEAL, "Proposal/Quotation"), "Status Change", deal, deal)
		self.assertIn(back, used)
		self.assertEqual(sum(1 for u in used if u[:2] == (node(DEAL, "Qualification"), node(DEAL, "Negotiation"))), 1)
		designed = [("START", node(DEAL, "Qualification"), "Manual"), (node(DEAL, "Qualification"), node(DEAL, "Negotiation"), "Status Change"), (node(DEAL, "Proposal/Quotation"), node(DEAL, "Negotiation"), "Status Change")]
		out = checks.check_paths(self.deal_case(deal), snapshot(designed))
		self.assertEqual([e["transition"] for e in out], ["CRM Deal · Negotiation -> CRM Deal · Proposal/Quotation (Status Change)"])
		graph = build_cycle_graph(CYCLE)  # no variant names the moves: the explorer shows the position ladder
		moves = [(e["from"], e["to"]) for e in graph["edges"] if e["kind"] == "Status Change" and e["from"].startswith(DEAL)]
		self.assertEqual(moves[0], (node(DEAL, "Qualification"), node(DEAL, "Demo/Making")))
		self.assertEqual(len(moves), len(status.statuses(DEAL)) - 1)

	def test_status_move_role_lane(self):
		frappe.get_doc({"doctype": "Intel User Lane", "user": CLERK, "lane": "Accounts", "company": TEST_COMPANY, "valid_from": "2026-01-01"}).insert(ignore_permissions=True)
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Demo/Making", at(1), SELLER), ("Proposal/Quotation", at(2), CLERK)])
		roles = [{"doctype_name": DEAL, "action": "Status Change", "lane": "Sales"}]
		out = checks.check_roles(self.deal_case(deal), snapshot([], roles))
		self.assertEqual([(e["ref_name"], e["user"], e["lane"], e["transition"]) for e in out], [(deal, CLERK, "Accounts", f"Status Change by {CLERK}")])
		self.assertEqual(out[0]["ts"], at(2))

	def test_crm_case_company_from_owner(self):
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER)])
		frappe.local.intel_owner_company = {}
		self.assertEqual(cases._doc_info(DEAL, deal)["company"], TEST_COMPANY)
		self.assertNotIn(deal, [r.name for r in cases._doc_rows(DEAL, "Demo Retail Co")])
		cases.build_cases(CYCLE, company=TEST_COMPANY)
		case = frappe.db.get_value("Intel Case", {"cycle": CYCLE, "anchor_name": deal}, ["company", "status"], as_dict=True)
		self.assertEqual((case.company, case.status), (TEST_COMPANY, "Unmeasured"))
		frappe.db.delete("DefaultValue", {"parent": SELLER, "defkey": "company"})
		frappe.clear_cache(user=SELLER)
		frappe.local.intel_owner_company = {}
		self.assertEqual(cases.owner_company(SELLER), frappe.defaults.get_global_default("company"))

	def test_plain_cycles_unchanged(self):
		from flowlane.intel.design.generate import _perm_roles

		for cycle in ("P2P", "O2C", "MFG", "INV"):
			graph = build_cycle_graph(cycle)
			self.assertFalse(any("status" in n for n in graph["nodes"]), cycle)
			self.assertFalse(any(e["kind"] == "Status Change" for e in graph["edges"]), cycle)
			self.assertEqual(nodes.NodeIndex(cycle).status_doctypes(), set())
		self.assertNotIn("Status Change", _perm_roles("Purchase Order"))
		graph = cases.Graph("P2P")
		self.assertEqual(graph.walks, {})
		po = frappe.get_all("Purchase Order", limit=1, pluck="name")
		if po:
			self.assertEqual(graph.link_nodes(("Material Request", "x"), ("Purchase Order", po[0])), ("Material Request", "Purchase Order"))

	def test_documents_status_edge(self):
		from flowlane.intel.api.govern import status_documents

		lead = make_doc(LEAD, [("New", at(0), SELLER), ("Qualified", at(1), SELLER)])
		deal = make_doc(DEAL, [("Qualification", at(2), SELLER), ("Won", at(4), SELLER)])
		other = make_doc(DEAL, [("Qualification", at(2), SELLER), ("Lost", at(3), SELLER)], lost_reason="Pricing")
		self.link(lead, deal)
		frappe.local.intel_owner_company = {}
		pack = frappe._dict(cycle=CYCLE, company=TEST_COMPANY)
		self.assertEqual(status_documents(pack, node(DEAL, "Qualification"), node(DEAL, "Won")), [(deal, deal)])
		self.assertEqual(status_documents(pack, node(DEAL, "Qualification"), node(DEAL, "Lost")), [(other, other)])
		self.assertEqual(status_documents(pack, node(LEAD, "Qualified"), node(DEAL, "Qualification")), [(lead, deal)])
		self.assertEqual(status_documents(frappe._dict(cycle=CYCLE, company="Demo Retail Co"), node(DEAL, "Qualification"), node(DEAL, "Won")), [])

	def test_mined_link_company_from_owner(self):
		from flowlane.intel.govern import links

		lead = make_doc(LEAD, [("New", at(0), SELLER)])
		deal = make_doc(DEAL, [("Qualification", at(1), SELLER)], lead=lead)
		frappe.local.intel_owner_company = {}
		tr = frappe.get_all("Intel Transition", filters={"from_doctype": LEAD, "to_doctype": DEAL, "kind": "Header Link", "active": 1, "link_field": "lead"}, fields=links._FIELDS)
		pairs = [p for p in links._pairs(tr[0], None) if p["to_name"] == deal]
		self.assertEqual([(p["from_name"], p["company"]) for p in pairs], [(lead, TEST_COMPANY)])
