"""HRMS cycles (HTP payroll, EXP expense): catalogue, extracted edges, and a cycle whose app is not installed."""

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel import nodes
from flowlane.intel.catalog.seed import _upsert, ensure_catalog
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company
from flowlane.intel.extract.runner import run_extraction
from flowlane.intel.govern import cases, checks, stats
from flowlane.intel.graph.cycle_graph import build_cycle_graph

JE = "Journal Entry"
ABSENT_APP, ABSENT_DOCTYPE = "intel_absent_app", "Intel Absent Payroll"


def _active(from_doctype, to_doctype, kind):
	return frappe.get_all(
		"Intel Transition",
		filters={"from_doctype": from_doctype, "to_doctype": to_doctype, "kind": kind, "active": 1},
		fields=["name", "link_child_doctype", "link_field", "condition_text"],
	)


class TestHrmsCatalog(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()
		self.addCleanup(frappe.db.rollback)

	def test_htp_exp_seeded(self):
		htp, exp = frappe.get_doc("Intel Cycle", "HTP"), frappe.get_doc("Intel Cycle", "EXP")
		self.assertEqual((htp.anchor_doctype, exp.anchor_doctype), ("Payroll Entry", "Expense Claim"))
		self.assertEqual((htp.required_app, exp.required_app), ("hrms", "hrms"))
		self.assertEqual(
			[n["id"] for n in nodes.member_nodes("HTP")],
			["Salary Structure Assignment", "Additional Salary", "Payroll Entry", "Salary Slip", f"{JE}·Journal Entry", f"{JE}·Bank Entry", f"{JE}·Cash Entry"],
		)
		self.assertEqual(
			[n["id"] for n in nodes.member_nodes("EXP")],
			["Employee Advance", "Expense Claim", "Payment Entry", f"{JE}·Bank Entry", f"{JE}·Cash Entry", f"{JE}·Journal Entry"],
		)
		self.assertEqual(nodes.discriminator("HTP", JE), ("voucher_type", ["Journal Entry", "Bank Entry", "Cash Entry"]))
		# R30: an employee payment is an expense payment, never a P2P / O2C one
		self.assertEqual(nodes.member_filters("EXP", "Payment Entry"), {"party_type": "Employee"})
		self.assertEqual(nodes.member_filters("P2P", "Payment Entry"), {"party_type": "Supplier"})

	def test_htp_edges_extracted(self):
		run_extraction()
		header = _active("Payroll Entry", "Salary Slip", "Header Link")
		self.assertEqual([(t.link_child_doctype, t.link_field) for t in header], [("Salary Slip", "payroll_entry")])
		for source in ("Payroll Entry", "Employee Advance", "Expense Claim"):
			refs = _active(source, JE, "Payment Reference")
			self.assertEqual([(t.link_child_doctype, t.link_field, t.condition_text) for t in refs], [("Journal Entry Account", "reference_name", "doctype_field=reference_type")], source)
		for source in ("Expense Claim", "Employee Advance"):
			self.assertEqual(len(_active(source, "Payment Entry", "Payment Reference")), 1, source)
		self.assertEqual([(t.link_child_doctype, t.link_field) for t in _active("Additional Salary", "Salary Slip", "Header Link")], [("Salary Detail", "additional_salary")])
		self.assertEqual([(t.link_child_doctype, t.link_field) for t in _active("Employee Advance", "Expense Claim", "Header Link")], [("Expense Claim Advance", "employee_advance")])
		# ERPNext's own journal references (Sales Invoice -> Journal Entry) stay unmapped
		self.assertFalse(_active("Sales Invoice", JE, "Payment Reference"))
		graph = build_cycle_graph("HTP")
		pairs = {(e["from"], e["to"], e["kind"]) for e in graph["edges"]}
		self.assertIn(("Payroll Entry", "Salary Slip", "Header Link"), pairs)
		self.assertTrue({p for p in pairs if p[0] == "Payroll Entry" and p[1].startswith(JE) and p[2] == "Payment Reference"})
		self.assertFalse(graph["notes"])


class TestCycleMembersMissingApp(IntegrationTestCase):
	"""A cycle whose app is not installed: seeded anyway, members left out with a note, extraction and mining still run."""

	def setUp(self):
		ensure_test_company()
		self.addCleanup(frappe.db.rollback)
		row = {
			"cycle_name": "ZTAPP",
			"title": "Absent app",
			"anchor_doctype": ABSENT_DOCTYPE,
			"required_app": ABSENT_APP,
			"members": [
				{"member_doctype": ABSENT_DOCTYPE, "default_lane_hint": "HR", "is_start": 1, "is_end": 0},
				{"member_doctype": "Payment Entry", "default_lane_hint": "Accounts", "is_start": 0, "is_end": 1},
			],
		}
		_upsert("Intel Cycle", ("cycle_name",), row)
		frappe.get_doc(
			{"doctype": "Intel Link Spec", "child_doctype": ABSENT_DOCTYPE, "name_field": "amended_from", "kind": "Amend", "custom": 1}
		).insert(ignore_permissions=True, ignore_links=True)

	def test_cycle_members_missing_app(self):
		self.assertTrue(frappe.db.exists("Intel Cycle", "ZTAPP"))
		run = run_extraction()
		self.assertEqual(frappe.db.get_value("Intel Extractor Run", run, "status"), "Done")
		self.assertFalse(frappe.db.exists("Intel Transition", {"active": 1, "to_doctype": ABSENT_DOCTYPE}))
		graph = build_cycle_graph("ZTAPP")
		self.assertEqual([n["id"] for n in graph["nodes"]], ["Payment Entry", "__new__"])
		self.assertEqual(len(graph["notes"]), 1)
		self.assertIn("App not installed", graph["notes"][0])
		self.assertIn(ABSENT_APP, graph["notes"][0])
		self.assertIn(ABSENT_DOCTYPE, graph["notes"][0])
		built = cases.build_cases("ZTAPP", company=TEST_COMPANY)
		self.assertEqual(built["cases"], built["orphans"])  # no anchor cases: the anchor DocType is not on this site
		checks.run_checks("ZTAPP", company=TEST_COMPANY)
		stats.compute_stats("ZTAPP", company=TEST_COMPANY)
