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
			sorted(_names("HTP")), sorted(["Standard payroll", "Additional salary", "Direct salary slip", "Cancel & amend"])  # Manual bank payment retired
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


class TestSystemBookedAndDirectSlips(IntegrationTestCase):
	"""I2: the payroll accrual journal is booked by HRMS inside the HR user's request (not role-checked, noted).
	Review Focus #2: a salary slip made outside a payroll run is a Path exception unless "Direct salary slip" is designed."""

	def setUp(self):
		from flowlane.intel import test_nodes as tn

		ensure_test_company()
		ensure_catalog()
		self.addCleanup(frappe.db.rollback)
		self.tn = tn

	def test_accrual_node_is_system_booked(self):
		from flowlane.intel.nodes import NodeIndex

		self.assertEqual(NodeIndex("HTP").system_booked(), {f"{JE}·Journal Entry"})
		node = next(n for n in build_cycle_graph("HTP")["nodes"] if n["id"] == f"{JE}·Journal Entry")
		self.assertTrue(node.get("system_booked"))

	def test_role_check_skips_system_booked_node(self):
		je = self.tn.raw_doc(JE, TEST_COMPANY, voucher_type="Journal Entry")
		node = f"{JE}·Journal Entry"
		frappe.get_doc(
			{"doctype": "Intel Event", "ref_doctype": JE, "ref_name": je, "company": TEST_COMPANY, "event": "Submitted", "ts": frappe.utils.now_datetime(), "user": "test@example.com", "lane": "HR", "ts_quality": "Exact", "source": "System"}
		).insert(ignore_permissions=True)
		snapshot = {"roles": [{"lane": "Accounts", "doctype_name": JE, "action": "Submit"}]}
		make = lambda: CaseCtx(None, TEST_COMPANY, "Payroll Entry", "x", docs=[(JE, je)], node_of={(JE, je): node})  # noqa: E731
		plain = make()
		self.assertEqual(len(checks.check_roles(plain, snapshot)), 1)  # without the flag: HR did Submit on a JE
		case = make()
		self.assertEqual(checks.check_roles(case, snapshot, {node}), [])
		self.assertEqual(case.notes, [f"role not checked: {JE} · Journal Entry is booked by the system inside another step"])

	def _slip_case(self):
		from flowlane.intel.govern import cases

		slip = self.tn.raw_doc("Salary Slip", TEST_COMPANY)
		cases.build_cases("HTP", company=TEST_COMPANY)
		case = frappe.get_doc("Intel Case", {"cycle": "HTP", "anchor_doctype": "Salary Slip", "anchor_name": slip})
		return slip, cases.case_ctx(cases.Graph("HTP"), case)

	def _snapshot(self, direct: bool):
		steps = [{"step_id": d, "doctype": d} for d in ("Payroll Entry", "Salary Slip")]
		connections = [{"from": "Payroll Entry", "to": "Salary Slip", "kind": "Header Link"}]
		if direct:
			connections.append({"from": "START", "to": "Salary Slip", "kind": "Manual"})
		return {"cycle": "HTP", "steps": steps, "connections": connections, "rules": [], "roles": []}

	def test_direct_slip_flagged(self):
		slip, ctx = self._slip_case()  # an orphan case: no payroll entry reaches it
		found = checks.check_paths(ctx, self._snapshot(direct=False))
		self.assertEqual([(e["exception_type"], e["ref_name"], e["transition"]) for e in found], [("Path", slip, "(new) -> Salary Slip (Manual)")])
		self.assertEqual(checks.check_paths(ctx, self._snapshot(direct=True)), [])


class TestClaimantLane(IntegrationTestCase):
	def test_claim_steps_in_claimant_lane(self):
		from flowlane.intel.graph.site_config import lane_for

		self.assertEqual(lane_for("Expense Claim", "Employee")["lane"], "Employee")
		self.assertEqual(lane_for("Employee Advance", "Employee")["lane"], "Employee")
		self.assertEqual(lane_for("Purchase Order", "Purchase")["lane"], "Purchase")  # submitter hint: unchanged
