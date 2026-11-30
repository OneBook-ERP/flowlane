"""E3 governance over time (Plan 9 review fixes): steps judged by the pack in force when they happened (I1), the frozen
lane-based case company (I2), links of deleted or re-used documents (I3), steps the status log cannot vouch for (I5)."""

import json
from datetime import timedelta

import frappe

from flowlane.intel import nodes, status
from flowlane.intel.design.testing import TEST_COMPANY, TEST_COMPANY_2, ensure_test_company
from flowlane.intel.govern import cases, checks, links
from flowlane.intel.test_status import CLERK, CYCLE, DEAL, LEAD, LOG, SELLER, StatusFixture, at, make_doc, node, snapshot

LADDER = ["Qualification", "Demo/Making", "Proposal/Quotation"]


def ladder(*extra) -> list:
	moves = [(node(DEAL, a), node(DEAL, b), "Status Change") for a, b in zip(LADDER, LADDER[1:], strict=False)]
	return [("START", node(DEAL, "Qualification"), "Manual"), *moves, *extra]


class GovernanceTestCase(StatusFixture):
	def setUp(self):
		super().setUp()
		frappe.db.delete("Intel Signed Pack", {"cycle": CYCLE})

	def sign(self, connections: list, effective, previous: str | None = None, roles=()) -> str:
		"""A signed pack of the test cycle (only what governance reads: cycle, company, dates, snapshot)."""
		if previous:
			frappe.db.set_value("Intel Signed Pack", previous, "status", "Superseded")
		doc = frappe.new_doc("Intel Signed Pack")
		doc.update(dict(
			process_map="_tstat", cycle=CYCLE, company=TEST_COMPANY, status="Signed", version="2.0" if previous else "1.0",
			effective_from=effective, previous_pack=previous, snapshot=json.dumps({"cycle": CYCLE, **snapshot(connections, roles)}),
		))
		doc.name = frappe.generate_hash(length=10)
		doc.db_insert()
		return doc.name

	def govern(self) -> dict:
		cases.build_cases(CYCLE, company=TEST_COMPANY)
		checks.run_checks(CYCLE, company=TEST_COMPANY)
		rows = frappe.get_all("Intel Exception", filters={"cycle": CYCLE, "stale": 0}, fields=["ref_name", "transition", "pack", "exception_type"])
		out: dict = {}
		for r in rows:
			out.setdefault(r.ref_name, []).append((r.exception_type, r.transition, r.pack))
		return out

	def case(self, deal: str):
		return frappe.db.get_value("Intel Case", {"cycle": CYCLE, "anchor_name": deal}, ["company", "status", "pack", "notes"], as_dict=True)

	# ------------------------------------------------------------ I1: the pack in force at each step

	def test_move_allowed_by_resigned_pack(self):
		v1 = self.sign(ladder(), at(-10))
		v2 = self.sign(ladder((node(DEAL, "Demo/Making"), node(DEAL, "Won"), "Status Change")), at(5), previous=v1)
		won = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Demo/Making", at(1), SELLER), ("Won", at(6), SELLER)])
		lost = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Demo/Making", at(1), SELLER), ("Lost", at(6), SELLER)], lost_reason="Pricing")
		early = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Demo/Making", at(1), SELLER), ("Won", at(2), SELLER)])
		found = self.govern()
		self.assertNotIn(won, found)  # v2, in force at the move, designs Demo/Making -> Won
		self.assertEqual(found[lost], [("Path", "CRM Deal · Demo/Making -> CRM Deal · Lost (Status Change)", v2)])
		self.assertEqual(found[early], [("Path", "CRM Deal · Demo/Making -> CRM Deal · Won (Status Change)", v1)])
		self.assertEqual(self.case(won).pack, v1)  # the case is still keyed to its creation's pack
		ts = frappe.db.get_value("Intel Exception", {"ref_name": lost, "cycle": CYCLE}, "ts")
		self.assertEqual(ts, at(6))  # a status move's Path exception carries the move's time

	def test_pre_signature_deal_governed_after_signature(self):
		v1 = self.sign(ladder(), at(2))
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Proposal/Quotation", at(1), SELLER), ("Won", at(3), SELLER)])
		found = self.govern()
		case = self.case(deal)
		self.assertEqual((case.status, case.pack), ("Measured", v1))  # m2: the pack in force for the owner's company
		self.assertEqual(found[deal], [("Path", "CRM Deal · Proposal/Quotation -> CRM Deal · Won (Status Change)", v1)])
		self.assertIn("steps before the first signed pack are not checked", case.notes)

	# ------------------------------------------------------------ I2: frozen, lane-based company

	def test_session_default_and_later_lane_do_not_move_cases(self):
		ensure_test_company(TEST_COMPANY_2, "TIC2")
		self.sign(ladder(), at(-10))  # a measured case: its company is frozen
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER)])
		self.govern()
		self.assertTrue(self.case(deal).pack)
		self.assertEqual(self.case(deal).company, TEST_COMPANY)
		frappe.defaults.set_user_default("company", TEST_COMPANY_2, SELLER)  # the Session Defaults dialog
		frappe.get_doc({"doctype": "Intel User Lane", "user": SELLER, "lane": "Sales", "company": TEST_COMPANY_2, "valid_from": "2026-08-01"}).insert(ignore_permissions=True)
		cases.reset_run_caches()
		self.assertEqual(cases.owner_company(SELLER, at(0)), TEST_COMPANY)  # the lane valid at creation
		frappe.db.set_value("Intel User Lane", {"user": SELLER, "valid_from": "2026-01-01"}, "company", TEST_COMPANY_2)  # re-homed lane
		cases.build_cases(CYCLE)
		self.assertEqual(self.case(deal).company, TEST_COMPANY)  # frozen on the case

	def test_lanes_entered_after_first_mining_rehome_unmeasured_cases(self):
		ensure_test_company(TEST_COMPANY_2, "TIC2")
		frappe.db.delete("Intel User Lane", {"user": SELLER})
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER)])
		cases.build_cases(CYCLE)  # exploratory mining: no lanes, no pack
		default = frappe.db.get_single_value("Global Defaults", "default_company")
		self.assertEqual(self.case(deal).company, default)
		# lanes entered "today", after the history they describe: the earliest lane covers older documents
		frappe.get_doc({"doctype": "Intel User Lane", "user": SELLER, "lane": "Sales", "company": TEST_COMPANY_2, "valid_from": "2026-11-30"}).insert(ignore_permissions=True)
		cases.build_cases(CYCLE)
		self.assertEqual(self.case(deal).company, TEST_COMPANY_2)

	def test_owner_lane_resolution_order(self):
		ensure_test_company(TEST_COMPANY_2, "TIC2")
		frappe.db.delete("Intel User Lane", {"user": SELLER})
		for company, since in ((TEST_COMPANY_2, "2026-03-01"), (TEST_COMPANY, "2026-06-01"), (TEST_COMPANY_2, "2026-06-01")):
			frappe.get_doc({"doctype": "Intel User Lane", "user": SELLER, "lane": "Sales", "company": company, "valid_from": since}).insert(ignore_permissions=True)
		cases.reset_run_caches()
		self.assertEqual(cases.owner_company(SELLER, "2026-04-01"), TEST_COMPANY_2)  # the row valid at creation
		self.assertEqual(cases.owner_company(SELLER, "2026-07-01"), TEST_COMPANY)  # two rows from one day: alphabetical
		self.assertEqual(cases.owner_company(SELLER, "2026-01-01"), TEST_COMPANY_2)  # before any row: the earliest
		self.assertEqual(cases.owner_company(CLERK, "2026-07-01"), frappe.db.get_single_value("Global Defaults", "default_company"))

	def test_status_drift_added_and_removed(self):
		from flowlane.intel.api.pack import status_drift

		snap = {"steps": [{"doctype": DEAL, "subtype": s} for s in ("Qualification", "Won", "Discovery")]}
		signed = max(frappe.get_all("CRM Deal Status", pluck="creation"))  # signed after the seeded statuses
		frappe.get_doc({"doctype": "CRM Deal Status", "deal_status": "Intel Test Stage", "position": 99, "type": "Ongoing"}).insert(ignore_permissions=True)
		notes = status_drift(snap, signed)
		self.assertTrue(any("Discovery no longer exist" in n for n in notes), notes)
		self.assertTrue(any("added since signing: Intel Test Stage" in n for n in notes), notes)
		self.assertFalse(any("Junk" in n or "Lost" in n for n in notes))  # older undesigned statuses are not drift

	def test_owner_company_mismatch_keeps_hand_off(self):
		from flowlane.intel.api.govern import status_documents
		from flowlane.intel.govern.stats import compute_stats

		lead = make_doc(LEAD, [("New", at(0), CLERK), ("Qualified", at(1), CLERK)], owner=CLERK)
		deal = make_doc(DEAL, [("Qualification", at(2), SELLER)])
		self.link(lead, deal, company=TEST_COMPANY_2)  # e.g. the lead side's company: not the case's
		self.sign(ladder(), at(-10))
		for doctype, name, ts in ((LEAD, lead, at(0)), (DEAL, deal, at(2))):  # as backfill records them
			frappe.get_doc({"doctype": "Intel Event", "ref_doctype": doctype, "ref_name": name, "event": "Created", "ts": ts, "user": SELLER, "source": "System"}).insert(ignore_permissions=True)
		self.govern()
		compute_stats(CYCLE, company=TEST_COMPANY)
		stat = frappe.get_all("Intel Edge Stat", filters={"cycle": CYCLE, "company": TEST_COMPANY, "from_doctype": LEAD, "to_doctype": DEAL}, fields=["from_subtype", "to_subtype", "count"])
		self.assertEqual(stat, [{"from_subtype": "Qualified", "to_subtype": "Qualification", "count": 1}])
		pack = frappe._dict(cycle=CYCLE, company=TEST_COMPANY)
		self.assertEqual(status_documents(pack, node(LEAD, "Qualified"), node(DEAL, "Qualification")), ([(lead, deal)], 1))

	# ------------------------------------------------------------ I3: deleted and re-used documents

	def test_deleted_target_pruned_no_ghost(self):
		lead = make_doc(LEAD, [("New", at(0), SELLER)])
		deal = make_doc(DEAL, [("Qualification", at(1), SELLER)])
		name = self.link(lead, deal)
		frappe.db.delete(LOG, {"parent": deal})
		frappe.db.delete(DEAL, {"name": deal})
		graph = cases.Graph(CYCLE)
		self.assertNotIn((LEAD, lead), graph.out)  # no ghost hand-off
		self.assertFalse(any(item[1] == node(DEAL, "Qualification") for item in graph.used(graph.component((LEAD, lead)))))
		self.assertGreaterEqual(links.prune_missing(), 1)
		self.assertFalse(frappe.db.exists("Intel Doc Link", name))

	def test_reused_name_not_attached_to_old_link(self):
		lead = make_doc(LEAD, [("New", at(0), SELLER)])
		deal = make_doc(DEAL, [("Qualification", at(1), SELLER)])
		name = self.link(lead, deal)
		frappe.db.set_value(DEAL, deal, "creation", at(9), update_modified=False)  # another deal under the same name
		self.assertNotIn((LEAD, lead), cases.Graph(CYCLE).out)
		links.prune_missing()
		self.assertFalse(frappe.db.exists("Intel Doc Link", name))

	# ------------------------------------------------------------ I5: steps the log cannot vouch for

	def test_renamed_status_is_noted(self):
		self.sign(ladder(), at(-10))
		deal = make_doc(DEAL, [("Qualification", at(0), SELLER), ("Discovery", at(1), SELLER), ("Demo/Making", at(2), SELLER)])
		visits = status.walks(DEAL, [deal])[deal]
		self.assertEqual([v.known for v in visits], [True, False, True])
		self.assertNotIn(deal, self.govern())
		self.assertIn("'Discovery' is no longer a CRM Deal status", self.case(deal).notes)

	def test_missing_log_entry_is_noted(self):
		self.sign([(node(DEAL, "Qualification"), node(DEAL, "Won"), "Status Change")], at(-10))  # Won has a designed inbound
		deal = make_doc(DEAL, [("Won", at(0), SELLER)])
		frappe.db.delete(LOG, {"parent": deal})
		self.assertEqual(status.walks(DEAL, [deal])[deal][0].source, "creation")
		self.assertNotIn(deal, self.govern())
		self.assertIn(f"entry not checked: CRM Deal {deal} has no status log", self.case(deal).notes)

	def test_synthetic_first_row(self):
		self.sign([(node(DEAL, "Qualification"), node(DEAL, "Negotiation"), "Status Change")], at(-10))
		deal = make_doc(DEAL, [("Negotiation", at(0), SELLER)])
		frappe.db.delete(LOG, {"parent": deal})  # CRM's catch-up row, written long after creation: one minute long
		late = at(20)
		for i, (a, b, start, end) in enumerate(((("Negotiation", "Won", late - timedelta(minutes=1), late)),)):
			row = frappe.get_doc({"doctype": LOG, "parent": deal, "parenttype": DEAL, "parentfield": "status_change_log", "idx": i + 1, "from": a, "to": b, "from_date": start, "to_date": end, "log_owner": SELLER})
			row.name = frappe.generate_hash(length=10)
			row.db_insert()
		frappe.db.set_value(DEAL, deal, "status", "Won", update_modified=False)
		visits = status.walks(DEAL, [deal])[deal]
		self.assertEqual([(v.status, v.source) for v in visits], [("Negotiation", "synthetic"), ("Won", "log")])
		found = self.govern()
		self.assertEqual(found[deal], [("Path", "CRM Deal · Negotiation -> CRM Deal · Won (Status Change)", found[deal][0][2])])  # the move is real
		self.assertIn("has a status log that starts after its creation", self.case(deal).notes)
