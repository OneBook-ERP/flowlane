from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.govern import checks
from flowlane.intel.govern.test_cases import (
	MR, OTHER, PI, PO, USER, CaseTestCase, approval_rule, conn, snapshot,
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
		self.assertEqual([e.ref_name for e in roles], [chain["po"]])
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
