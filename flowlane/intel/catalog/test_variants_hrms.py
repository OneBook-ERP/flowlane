import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.catalog.variants import resolve_variant_steps
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company
from flowlane.intel.extract.runner import run_extraction
from flowlane.intel.govern import checks
from flowlane.intel.govern.cases import CaseCtx
from flowlane.intel.graph.cycle_graph import build_cycle_graph

JE = "Journal Entry"


def _names(cycle):
	return frappe.get_all("Intel Variant", filters={"cycle": cycle}, pluck="variant_name")


class TestVariantsHrms(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def test_htp_variants_seeded(self):
		self.assertEqual(
			sorted(_names("HTP")), sorted(["Standard payroll", "Additional salary", "Direct salary slip", "Manual bank payment", "Cancel & amend"])
		)
		self.assertEqual(frappe.get_all("Intel Variant", filters={"cycle": "HTP", "is_default": 1}, pluck="variant_name"), ["Standard payroll"])

	def test_exp_variants_seeded(self):
		self.assertEqual(
			sorted(_names("EXP")), sorted(["Claim and reimburse", "Advance then claim", "Advance return", "Claim paid by journal", "Cancel & amend"])
		)
		self.assertEqual(frappe.get_all("Intel Variant", filters={"cycle": "EXP", "is_default": 1}, pluck="variant_name"), ["Claim and reimburse"])

	def test_hrms_steps_available(self):
		for cycle in ("HTP", "EXP"):
			for name in _names(cycle):
				steps = resolve_variant_steps(name, cycle=cycle)
				self.assertTrue(steps)
				for step in steps:
					self.assertTrue(step["available"], f"{cycle} {name}: {step}")
		standard = resolve_variant_steps("Standard payroll", cycle="HTP")
		self.assertEqual([s["to_node"] for s in standard], ["Salary Slip", f"{JE}·Journal Entry", f"{JE}·Bank Entry"])

	def test_htp_graph_edges(self):
		run_extraction()
		self.addCleanup(frappe.db.rollback)
		graph = build_cycle_graph("HTP")
		pairs = {(e["from"], e["to"], e["kind"]) for e in graph["edges"] if e["in_variant"]}
		for pair in (
			("Payroll Entry", "Salary Slip", "Header Link"),
			("Payroll Entry", f"{JE}·Journal Entry", "Payment Reference"),
			("Payroll Entry", f"{JE}·Bank Entry", "Payment Reference"),
			("__new__", f"{JE}·Bank Entry", "Manual"),
		):
			self.assertIn(pair, pairs)
		standard = next(v for v in graph["variants"] if v["name"] == "Standard payroll")
		self.assertTrue(standard["available"] and standard["is_default"])


class TestExpenseApproval(IntegrationTestCase):
	"""Expense Claim approval is a field (approval_status), not a Workflow: checked only through a signed Workflow rule."""

	def setUp(self):
		from flowlane.intel import test_nodes as tn

		ensure_test_company()
		self.addCleanup(frappe.db.rollback)
		self.claim = tn.raw_doc("Expense Claim", TEST_COMPANY, approval_status="Draft", total_claimed_amount=900)

	def _case(self):
		return CaseCtx(None, TEST_COMPANY, "Expense Claim", self.claim, docs=[("Expense Claim", self.claim)])

	def _snapshot(self, rules=()):
		return {"cycle": "EXP", "steps": [{"step_id": "s1", "doctype": "Expense Claim"}], "connections": [], "rules": list(rules), "roles": []}

	def test_exp_approval_without_workflow(self):
		case = self._case()
		self.assertEqual(checks.check_approvals(case, self._snapshot()), [])
		self.assertEqual(len(case.notes), 1)
		self.assertIn("approval_status", case.notes[0])

	def test_exp_approval_with_workflow_rule(self):
		rule = {
			"rule_type": "Approval",
			"machine_checkable": 1,
			"rule_field": "total_claimed_amount",
			"rule_op": ">",
			"rule_value": "0",
			"approving_lane": "Expense Approver",
			"approval_state": "Approved",
			"plain_text": "Total Claimed Amount > 0",
			"source": "Workflow",
			"step_id": "s1",
		}
		frappe.get_doc(
			{"doctype": "Intel Event", "ref_doctype": "Expense Claim", "ref_name": self.claim, "company": TEST_COMPANY, "event": "Submitted", "ts": frappe.utils.now_datetime(), "user": "Administrator", "ts_quality": "Exact", "source": "System"}
		).insert(ignore_permissions=True)
		case = self._case()
		found = checks.check_approvals(case, self._snapshot([rule]))
		self.assertEqual([(e["exception_type"], e["ref_name"]) for e in found], [("Approval", self.claim)])
		self.assertFalse([n for n in case.notes if "approval_status" in n])
