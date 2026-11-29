import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog


class TestCatalogSeed(IntegrationTestCase):
	def test_seed_counts(self):
		ensure_catalog()
		self.assertEqual(frappe.db.count("Intel Cycle"), 8)  # P2P, O2C, MFG, INV, HTP, EXP, LEAD, DEAL
		self.assertEqual(len(frappe.get_doc("Intel Cycle", "P2P").members), 8)
		self.assertGreaterEqual(frappe.db.count("Intel Link Spec"), 6)
		self.assertEqual(frappe.db.count("Intel Setting Gate"), 6)
		self.assertGreaterEqual(frappe.db.count("Intel Phrase"), 9)

	def test_seed_idempotent(self):
		ensure_catalog()
		doctypes = ("Intel Cycle", "Intel Link Spec", "Intel Setting Gate", "Intel Phrase")
		before = {d: frappe.db.count(d) for d in doctypes}
		ensure_catalog()
		self.assertEqual({d: frappe.db.count(d) for d in doctypes}, before)

	def test_custom_row_not_overwritten(self):
		ensure_catalog()
		name = frappe.db.get_value("Intel Phrase", {"pattern": "docstatus == 1"})
		frappe.db.set_value("Intel Phrase", name, {"plain_text": "mine", "custom": 1})
		ensure_catalog()
		self.assertEqual(frappe.db.get_value("Intel Phrase", name, "plain_text"), "mine")

	def test_custom_cycle_and_link_spec_not_overwritten(self):
		ensure_catalog()
		cycle = frappe.db.get_value("Intel Cycle", {"cycle_name": "P2P"})
		frappe.db.set_value("Intel Cycle", cycle, {"title": "Mine", "custom": 1})
		spec = frappe.db.get_value("Intel Link Spec", {"kind": "Payment Reference"})
		frappe.db.set_value("Intel Link Spec", spec, {"doctype_field": "mine", "custom": 1})
		ensure_catalog()
		self.assertEqual(frappe.db.get_value("Intel Cycle", cycle, "title"), "Mine")
		self.assertEqual(frappe.db.get_value("Intel Link Spec", spec, "doctype_field"), "mine")
