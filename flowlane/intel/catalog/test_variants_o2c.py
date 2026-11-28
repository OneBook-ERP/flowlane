import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.catalog.variants import resolve_variant_steps, variant_available

CYCLE = "O2C"


def _names():
	return frappe.get_all("Intel Variant", filters={"cycle": CYCLE}, pluck="variant_name")


class TestVariantsO2C(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def test_o2c_variants_seeded(self):
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": CYCLE}), 10)
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": CYCLE, "is_default": 1}), 1)

	def test_o2c_steps_available(self):
		for name in _names():
			steps = resolve_variant_steps(name, cycle=CYCLE)
			self.assertTrue(steps)
			for step in steps:
				self.assertTrue(step["available"], f"{name}: {step}")

	def test_o2c_unavailable_variant_graceful(self):
		self.assertTrue(variant_available("Lead-led", cycle=CYCLE))
		for t in frappe.get_all(
			"Intel Transition",
			filters={"from_doctype": "Lead", "to_doctype": "Opportunity", "kind": "Mapper"},
			pluck="name",
		):
			frappe.db.set_value("Intel Transition", t, "active", 0)
		self.assertFalse(variant_available("Lead-led", cycle=CYCLE))
		steps = resolve_variant_steps("Lead-led", cycle=CYCLE)
		self.assertEqual([s["available"] for s in steps], [False, True])

	def test_o2c_standard_pins_methods(self):
		std = {(s["from_doctype"], s["to_doctype"]): s for s in resolve_variant_steps("Standard", cycle=CYCLE)}
		method = frappe.db.get_value("Intel Transition", std[("Quotation", "Sales Order")]["transition"], "method")
		self.assertTrue(method.endswith("quotation._make_sales_order"), method)
