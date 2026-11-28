from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.catalog.variants import find_transition, resolve_variant_steps, variant_available

AVAILABLE = (
	"Standard",
	"Quotation-led",
	"RFQ-led",
	"Make-to-order direct",
	"Direct PO",
	"Skip receipt",
	"Advance payment against PO",
)


class TestVariants(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def test_p2p_variants_seeded(self):
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": "P2P"}), 13)
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": "P2P", "is_default": 1}), 1)

	def test_steps_resolve_to_active_transitions(self):
		for name in AVAILABLE:
			steps = resolve_variant_steps(name, cycle="P2P")
			self.assertTrue(steps)
			for step in steps:
				self.assertTrue(step["available"], f"{name}: {step}")

	def test_unavailable_when_transition_inactive(self):
		self.assertTrue(variant_available("Skip receipt", cycle="P2P"))
		for t in frappe.get_all(
			"Intel Transition",
			filters={"from_doctype": "Purchase Order", "to_doctype": "Purchase Invoice", "kind": "Mapper"},
			pluck="name",
		):
			frappe.db.set_value("Intel Transition", t, "active", 0)
		self.assertFalse(variant_available("Skip receipt", cycle="P2P"))

	def test_seed_idempotent(self):
		ensure_catalog()
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": "P2P"}), 13)

	def test_extraction_failure_does_not_abort_seed(self):
		frappe.db.delete("Intel Variant")
		frappe.db.delete("Intel Extractor Run")
		with patch("flowlane.intel.extract.runner.run_extraction", side_effect=RuntimeError("boom")):
			counts = ensure_catalog()
		self.assertEqual(counts["Intel Variant"], 0)
		self.assertEqual(frappe.db.count("Intel Variant"), 0)

	def test_cycle_filter(self):
		self.assertTrue(variant_available("Skip receipt", cycle="P2P"))

	def test_ambiguous_steps_pin_the_right_method(self):
		std = {(s["from_doctype"], s["to_doctype"]): s for s in resolve_variant_steps("Standard", cycle="P2P")}
		po_pr = frappe.db.get_value("Intel Transition", std[("Purchase Order", "Purchase Receipt")]["transition"], "method")
		self.assertTrue(po_pr.endswith("purchase_order.make_purchase_receipt"), po_pr)
		rfq = resolve_variant_steps("RFQ-led", cycle="P2P")[0]
		method = frappe.db.get_value("Intel Transition", rfq["transition"], "method")
		self.assertTrue(method.endswith("material_request.make_request_for_quotation"), method)

	def test_find_transition_prefers_own_module_without_hint(self):
		name, active = find_transition("Purchase Order", "Purchase Receipt", "Mapper")
		self.assertTrue(active)
		self.assertTrue(frappe.db.get_value("Intel Transition", name, "method").endswith("purchase_order.make_purchase_receipt"))
		self.assertEqual(name, find_transition("Purchase Order", "Purchase Receipt", "Mapper")[0])
