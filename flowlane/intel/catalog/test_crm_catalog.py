"""Frappe CRM catalogue: Lead management (LEAD) and Deal pipeline (DEAL) cycles, link specs and variants (Plan 9 Task 2)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel import nodes
from flowlane.intel.catalog.variants import resolve_variant_steps
from flowlane.intel.govern import cases
from flowlane.intel.graph.cycle_graph import build_cycle_graph

LEAD, DEAL, QT = "CRM Lead", "CRM Deal", "Quotation"
SC, HL = "Status Change", "Header Link"


def node(doctype: str, st: str | None = None) -> str:
	return nodes.node_id(doctype, st)


def edge_set(graph: dict, in_variant: bool | None = None) -> set:
	return {(e["from"], e["to"], e["kind"]) for e in graph["edges"] if in_variant is None or e["in_variant"] == in_variant}


class TestCrmCatalog(IntegrationTestCase):
	def test_crm_cycles_seeded(self):
		for cycle, anchor, status_member in (("LEAD", LEAD, LEAD), ("DEAL", DEAL, DEAL)):
			doc = frappe.get_doc("Intel Cycle", cycle)
			self.assertEqual((doc.anchor_doctype, doc.required_app), (anchor, "crm"))
			flows = [m.member_doctype for m in doc.members if m.status_flow]
			self.assertEqual(flows, [status_member])
		self.assertEqual([m.member_doctype for m in frappe.get_doc("Intel Cycle", "DEAL").members], [LEAD, DEAL, QT])

	def test_lead_variants_seeded(self):
		self._variants("LEAD", 5, "Standard qualification")

	def test_deal_variants_seeded(self):
		self._variants("DEAL", 6, "Standard pipeline")

	def _variants(self, cycle: str, count: int, default: str) -> None:
		rows = frappe.get_all("Intel Variant", filters={"cycle": cycle}, fields=["variant_name", "is_default"])
		self.assertEqual(len(rows), count)
		self.assertEqual([r.variant_name for r in rows if r.is_default], [default])
		for row in rows:
			steps = resolve_variant_steps(row.variant_name, cycle)
			self.assertTrue(all(s["available"] for s in steps), (cycle, row.variant_name, [s for s in steps if not s["available"]]))

	def test_crm_graph_edges(self):
		deal = build_cycle_graph("DEAL")
		designed = edge_set(deal, True)
		ladder = ["Qualification", "Demo/Making", "Proposal/Quotation", "Negotiation", "Ready to Close", "Won"]
		for a, b in zip(ladder, ladder[1:], strict=False):
			self.assertIn((node(DEAL, a), node(DEAL, b), SC), designed)
		self.assertIn((LEAD, node(DEAL, "Qualification"), HL), designed)
		self.assertIn((node(DEAL, "Won"), QT, HL), designed)
		self.assertIn((nodes.NEW, node(DEAL, "Qualification"), "Manual"), designed)
		self.assertNotIn((node(DEAL, "Won"), node(DEAL, "Lost"), SC), edge_set(deal))  # only named moves
		lead = build_cycle_graph("LEAD")
		self.assertIn((node(LEAD, "Qualified"), DEAL, HL), edge_set(lead, True))
		self.assertEqual(next(n for n in lead["nodes"] if n["id"] == node(LEAD, "Junk"))["status"]["type"], "Lost")
		code = frappe.get_all("Intel Transition", filters={"from_doctype": LEAD, "to_doctype": DEAL, "kind": "Code", "active": 1})
		self.assertEqual(code, [])  # CRM's hand-built create_deal is explained by the CRM Deal.lead header link

	def test_quotation_without_crm_deal_field(self):
		self.assertFalse(cases._has_fields(QT, {"no_such_field": ["is", "set"]}))
		claimed = cases.Membership("DEAL").allowed[QT]
		if frappe.get_meta(QT).has_field("crm_deal"):
			self.assertEqual(claimed, set(frappe.get_all(QT, filters={"crm_deal": ["is", "set"]}, pluck="name")))
		else:
			self.assertEqual(claimed, set())
		self.assertNotIn(QT, cases.Membership("O2C").allowed)  # O2C still claims every quotation

	def test_crm_cycles_without_app(self):
		apps = [a for a in frappe.get_installed_apps() if a != "crm"]
		with patch("frappe.get_installed_apps", return_value=apps):
			self.assertEqual(cases.build_cases("LEAD")["cases"], 0)
			self.assertEqual(cases.build_cases("DEAL")["cases"], 0)
		frappe.db.rollback()
