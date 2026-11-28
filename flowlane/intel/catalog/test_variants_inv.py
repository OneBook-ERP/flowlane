import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.catalog.variants import resolve_variant_steps, variant_available

CYCLE = "INV"


def _names():
	return frappe.get_all("Intel Variant", filters={"cycle": CYCLE}, pluck="variant_name")


class TestVariantsINV(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def test_inv_variants_seeded(self):
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": CYCLE}), 9)
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": CYCLE, "is_default": 1}), 1)

	def test_inv_steps_available(self):
		for name in _names():
			steps = resolve_variant_steps(name, cycle=CYCLE)
			self.assertTrue(steps)
			for step in steps:
				self.assertTrue(step["available"], f"{name}: {step}")

	def test_inv_unavailable_variant_graceful(self):
		self.assertTrue(variant_available("Pick-list fulfilment", cycle=CYCLE))
		for t in frappe.get_all(
			"Intel Transition",
			filters={"from_doctype": "Sales Order", "to_doctype": "Pick List", "kind": "Mapper"},
			pluck="name",
		):
			frappe.db.set_value("Intel Transition", t, "active", 0)
		self.assertFalse(variant_available("Pick-list fulfilment", cycle=CYCLE))
		steps = resolve_variant_steps("Pick-list fulfilment", cycle=CYCLE)
		self.assertEqual([s["available"] for s in steps], [False, True])

	def test_inv_requested_transfer_names_sub_types(self):
		step = resolve_variant_steps("Requested transfer", cycle=CYCLE)[0]
		self.assertEqual((step["from_node"], step["to_node"]), ("Material Request·Material Transfer", "Stock Entry·Material Transfer"))
