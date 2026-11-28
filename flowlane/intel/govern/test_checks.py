import json
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.govern import cases, checks
from flowlane.intel.design.testing import TEST_COMPANY
from flowlane.intel.govern.test_cases import (
	MR, OTHER, PI, PO, PR, USER, CaseTestCase, SubtypeCaseTestCase, approval_rule, conn, snapshot,
)


class TestChecks(CaseTestCase):
	def _chain_events(self, chain, po_user=USER, po_lane="Purchase"):
		self.event(PO, chain["po"], "Created", po_user, po_lane)
		self.event(PO, chain["po"], "Submitted", po_user, po_lane)

	def test_path_exception_for_skip_pr_when_not_designed(self):
		chain = self.chain(stages=("mr", "po", "pi"))
		self.make_pack()
		self.build()
		paths = self.exceptions("Path")
		self.assertEqual([e.transition for e in paths], [f"{PO} -> {PI} (Mapper)"])
		self.assertEqual(paths[0].ref_name, chain["pi"])
		self.assertFalse(self.case_of(chain).conforms)

	def test_no_exception_when_designed(self):
		chain = self.chain(stages=("mr", "po", "pi"))
		self.make_pack(snapshot([conn(PO, PI)]))  # matched by (from, to, kind), whatever the transition fingerprint
		self.build()
		self.assertFalse(self.exceptions("Path"))
		self.assertTrue(self.case_of(chain).path_ok)

	def test_creation_link_kinds_are_interchangeable(self):
		chain = self.chain(stages=("mr", "po", "pi"))
		self.make_pack(snapshot([conn(PO, PI, "Header Link")]))  # pair mined as a Mapper, designed as a Header Link
		self.build()
		self.assertFalse(self.exceptions("Path"))
		self.assertTrue(self.case_of(chain).path_ok)

	def test_expected_text_keeps_designed_kind(self):
		self.chain(stages=("mr", "po", "pi"))
		self.make_pack(snapshot([conn(MR, PO), conn(PO, PR), conn(PR, PI, "Header Link")]))  # PO -> PI skips the receipt
		self.build()
		expected = " ".join(frappe.get_all("Intel Exception", filters={"name": ["in", [e.name for e in self.exceptions("Path")]]}, pluck="expected"))
		self.assertIn("(Header Link)", expected)

	def test_direct_po_is_manual_entry_deviation(self):
		chain = self.chain(stages=("po",))
		self.make_pack()
		self.build()
		self.assertEqual([e.transition for e in self.exceptions("Path")], [f"(new) -> {PO} (Manual)"])
		self.assertEqual(self.exceptions("Path")[0].ref_name, chain["po"])

	def test_unmapped_user_role_exception(self):
		chain = self.chain(stages=("mr", "po"))
		self.event(MR, chain["mr"], "Created", USER, "Stock")
		self.event(PO, chain["po"], "Created", OTHER, None)  # no event lane, no Intel User Lane
		self.make_pack()
		self.build()
		roles = self.exceptions("Role")
		self.assertEqual(len(roles), 1)
		self.assertIn("unmapped user", roles[0].actual)

	def test_role_violation_detected(self):
		chain = self.chain(stages=("mr", "po"))
		self._chain_events(chain, po_lane="Stock")  # Stock lane acting on a Purchase-only doctype
		self.make_pack()
		self.build()
		roles = self.exceptions("Role")
		self.assertEqual({e.ref_name for e in roles}, {chain["po"]})
		self.assertIn("Stock", roles[0].actual)

	def test_user_lane_row_resolves_event_without_lane(self):
		chain = self.chain(stages=("mr", "po"))
		frappe.get_doc({"doctype": "Intel User Lane", "user": OTHER, "lane": "Purchase", "company": "_Test Intel Co"}).insert(ignore_permissions=True)
		self.event(PO, chain["po"], "Created", OTHER, None)
		self.make_pack()
		self.build()
		self.assertFalse(self.exceptions("Role"))

	def test_administrator_events_ignored(self):
		chain = self.chain(stages=("mr", "po"))
		self.event(PO, chain["po"], "Created", "Administrator", None)
		self.make_pack()
		self.build()
		self.assertFalse(self.exceptions("Role"))

	def _approval_case(self, approve=None, rate=10000):
		chain = self.chain(stages=("mr", "po"), rate=rate)  # qty 10 x rate -> above 50000
		t = now_datetime()
		self.event(PO, chain["po"], "Created", USER, "Purchase", add_to_date(t, minutes=-30))
		for lane, ts in approve or []:
			self.event(PO, chain["po"], "State Changed", USER, lane, add_to_date(t, minutes=ts), "Approved")
		self.event(PO, chain["po"], "Submitted", USER, "Purchase", t)
		return chain

	def _run(self, rules):
		self.make_pack(snapshot(rules=rules))
		with patch.object(checks, "_approval_state", return_value="Approved"):
			self.build()

	def test_approval_bypass_detected(self):
		chain = self._approval_case(approve=[])
		self._run([approval_rule()])
		exc = self.exceptions("Approval")
		self.assertEqual([e.ref_name for e in exc], [chain["po"]])
		self.assertIn("without reaching", exc[0].actual)

	def test_approval_ok_wrong_lane_and_late(self):
		ok = self._approval_case(approve=[("Purchase", -10)])
		self._run([approval_rule()])
		self.assertFalse(self.exceptions("Approval"))
		self.assertTrue(self.case_of(ok).approvals_ok)

	def test_approval_wrong_lane(self):
		self._approval_case(approve=[("Stock", -10)])
		self._run([approval_rule()])
		self.assertIn("not lane Purchase", self.exceptions("Approval")[0].actual)

	def test_approval_after_submit(self):
		self._approval_case(approve=[("Purchase", 5)])
		self._run([approval_rule()])
		self.assertIn("only after submit", self.exceptions("Approval")[0].actual)

	def test_small_po_needs_no_approval(self):
		self._approval_case(approve=[], rate=100)
		self._run([approval_rule()])
		self.assertFalse(self.exceptions("Approval"))

	def test_uncheckable_rule_skipped(self):
		chain = self._approval_case(approve=[])
		self._run([approval_rule(checkable=0)])
		self.assertFalse(self.exceptions("Approval"))
		self.assertIn("approval not checked", self.case_of(chain).notes)

	def test_rerun_preserves_justification(self):
		chain = self.chain(stages=("mr", "po", "pi"))
		self.make_pack()
		self.build()
		name = self.exceptions("Path")[0].name
		frappe.db.set_value("Intel Exception", name, {"status": "Justified", "justification": "Vendor emergency", "reviewed_by": "Administrator"})
		stats = self.build()
		self.assertEqual(stats["exceptions_new"], 0)
		rows = self.exceptions("Path")
		self.assertEqual(len(rows), 1)
		self.assertEqual((rows[0].status, rows[0].justification), ("Justified", "Vendor emergency"))
		self.assertEqual(frappe.db.get_value("Intel Exception", name, "reviewed_by"), "Administrator")

	def test_frozen_approval_state_used_without_workflow(self):
		self._approval_case(approve=[("Purchase", -10)])
		rule = {**approval_rule(), "approval_state": "Approved"}
		self.make_pack(snapshot(rules=[rule]))
		with patch.object(checks.site_config, "workflows_for", side_effect=AssertionError("workflow must not be read")):
			self.build()
		self.assertFalse(self.exceptions("Approval"))

	def test_fallback_to_current_workflow_adds_note(self):
		chain = self._approval_case(approve=[("Purchase", -10)])
		self._run([approval_rule()])
		self.assertIn("approval state read from current workflow", self.case_of(chain).notes)

	def test_unresolvable_approval_state_notes_not_checked(self):
		chain = self._approval_case(approve=[])
		self.make_pack(snapshot(rules=[approval_rule()]))
		with patch.object(checks, "_approval_state", return_value=None):
			self.build()
		case = self.case_of(chain)
		self.assertIn("approval not checked", case.notes)
		self.assertTrue(case.approvals_ok)
		self.assertFalse(self.exceptions("Approval"))

	def test_exception_not_produced_any_more_is_stale_then_live_again(self):
		chain = self.chain(stages=("mr", "po", "pi"))
		pack = self.make_pack()
		self.build()
		name = self.exceptions("Path")[0].name
		frappe.flags.intel_pack_write = True
		frappe.db.set_value("Intel Signed Pack", pack, "snapshot", json.dumps(snapshot([conn(PO, PI)])))
		self.build()
		self.assertEqual(frappe.db.get_value("Intel Exception", name, "stale"), 1)
		frappe.db.set_value("Intel Signed Pack", pack, "snapshot", json.dumps(snapshot()))
		self.build()
		self.assertEqual(frappe.db.get_value("Intel Exception", name, "stale"), 0)
		self.assertEqual(len(self.exceptions("Path")), 1)
		self.assertEqual(self.case_of(chain).conforms, 0)

	def test_same_document_exception_not_duplicated_across_cases(self):
		one = self.chain(stages=("mr", "po"))
		two = self.chain(stages=("mr", "po"))
		frappe.get_doc({"doctype": "Intel Doc Link", "from_doctype": PO, "from_name": two["po"], "to_doctype": PO, "to_name": one["po"], "company": TEST_COMPANY}).insert(ignore_permissions=True)
		self.event(MR, one["mr"], "Created", USER, "Stock")
		self.event(PO, one["po"], "Created", USER, "Stock")  # violation on one["po"]
		self.make_pack()
		self.build()
		self.build()
		self.assertEqual(len(self.exceptions("Role")), 1)

	def test_fingerprint_includes_the_cycle(self):
		from flowlane.flowlane_intel.doctype.intel_exception.intel_exception import exception_fingerprint

		chain = self.chain(stages=("mr", "po", "pi"))
		self.make_pack()
		self.build()
		row = frappe.get_doc("Intel Exception", self.exceptions("Path")[0].name)
		self.assertEqual(row.cycle, "P2P")
		args = (row.exception_type, row.ref_doctype, row.ref_name, row.transition)
		self.assertEqual(row.fingerprint, exception_fingerprint(*args, "P2P"))
		self.assertNotEqual(row.fingerprint, exception_fingerprint(*args, "O2C"))
		self.assertTrue(chain)


class TestSubtypeChecks(SubtypeCaseTestCase):
	def test_check_paths_by_subtype(self):
		"""Backflush without transfer (WO -> SE·Manufacture) is a path deviation when only WO -> SE·Transfer is designed."""
		from flowlane.intel.govern import report

		tn = self.tn
		designed = self.mfg_chain()
		backflush = self.mfg_chain(purposes=("Manufacture",))
		pack = self.make_mfg_pack()
		cases.build_cases(tn.MFG, company=TEST_COMPANY)
		checks.run_checks(tn.MFG, company=TEST_COMPANY)
		self.assertTrue(self.mfg_case(designed).path_ok)
		case = self.mfg_case(backflush)
		self.assertFalse(case.path_ok)
		paths = frappe.get_all("Intel Exception", filters={"case": case.name, "exception_type": "Path"}, fields=["ref_doctype", "ref_name", "transition", "expected"])
		self.assertEqual(len(paths), 1)
		self.assertEqual((paths[0].ref_doctype, paths[0].ref_name), (tn.SE, backflush["ses"][0]))
		self.assertEqual(paths[0].transition, "Work Order -> Stock Entry · Manufacture (Mapper)")
		self.assertIn("Stock Entry · Material Transfer for Manufacture -> Stock Entry · Manufacture (Mapper)", paths[0].expected)
		devs = report.path_deviations(pack)
		self.assertEqual(devs, [{"from_doctype": tn.WO, "to_doctype": tn.SE_MFG, "count": 1}])
		graph, deviations = report.governance_graph(self.mfg_snapshot(), [], [], devs)
		self.assertEqual([(d["from"], d["to"]) for d in deviations], [(tn.WO, tn.SE_MFG)])
		self.assertEqual(sum(1 for n in graph["nodes"] if n["id"] == tn.SE_MFG), 1)  # the designed node, not an outside one

	def test_subtype_step_rule_binds_its_subtype(self):
		tn = self.tn
		chain = self.mfg_chain()
		rule = {"rule_type": "Approval", "machine_checkable": 1, "rule_field": "docstatus", "rule_op": ">=", "rule_value": "0", "approving_lane": "Quality", "plain_text": "QC", "source": "Manual", "step_id": tn.SE_MFG, "approval_state": "Approved"}
		snap = self.mfg_snapshot()
		snap["rules"] = [rule]
		self.make_mfg_pack(snap)
		cases.build_cases(tn.MFG, company=TEST_COMPANY)
		checks.run_checks(tn.MFG, company=TEST_COMPANY)
		refs = frappe.get_all("Intel Exception", filters={"case": self.mfg_case(chain).name, "exception_type": "Approval"}, pluck="ref_name")
		self.assertEqual(refs, [chain["ses"][1]])  # only the Manufacture entry, not the transfer
