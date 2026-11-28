import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.catalog.variants import resolve_variant_steps, variant_available

CYCLE = "MFG"


def _names():
	return frappe.get_all("Intel Variant", filters={"cycle": CYCLE}, pluck="variant_name")


class TestVariantsMFG(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def test_mfg_variants_seeded(self):
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": CYCLE}), 11)
		self.assertEqual(frappe.db.count("Intel Variant", {"cycle": CYCLE, "is_default": 1}), 1)

	def test_mfg_steps_available(self):
		for name in _names():
			steps = resolve_variant_steps(name, cycle=CYCLE)
			self.assertTrue(steps)
			for step in steps:
				self.assertTrue(step["available"], f"{name}: {step}")

	def test_mfg_unavailable_variant_graceful(self):
		self.assertTrue(variant_available("With job cards", cycle=CYCLE))
		for t in frappe.get_all(
			"Intel Transition",
			filters={"from_doctype": "Work Order", "to_doctype": "Job Card", "kind": "Header Link"},
			pluck="name",
		):
			frappe.db.set_value("Intel Transition", t, "active", 0)
		self.assertFalse(variant_available("With job cards", cycle=CYCLE))
		steps = resolve_variant_steps("With job cards", cycle=CYCLE)
		self.assertEqual([s["available"] for s in steps], [False, True, True])

	def test_mfg_steps_name_sub_types(self):
		standard = resolve_variant_steps("Standard", cycle=CYCLE)
		self.assertEqual(
			[s["to_node"] for s in standard],
			["Work Order", "Stock Entry·Material Transfer for Manufacture", "Stock Entry·Manufacture"],
		)
