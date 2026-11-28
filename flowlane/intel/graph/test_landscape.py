import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.api.landscape import get_landscape
from flowlane.intel.graph import landscape
from flowlane.intel.graph.landscape import build_landscape

FP = "test-landscape-handoff"


class TestLandscape(IntegrationTestCase):
	def setUp(self):
		frappe.cache.delete_value(f"{landscape.CACHE_KEY}:{frappe.local.site}")
		self.addCleanup(frappe.db.rollback)

	def _module(self, data, name):
		return next(m for m in data["modules"] if m["name"] == name)

	def test_modules_and_counts(self):
		data = build_landscape()
		names = {m["name"] for m in data["modules"]}
		self.assertTrue({"Selling", "Buying", "Stock", "Accounts"} <= names)
		self.assertFalse(names & {"Core", "Desk", "Custom", "Flowlane"})
		accounts = self._module(data, "Accounts")
		self.assertEqual(accounts["app"], "erpnext")
		self.assertLessEqual(len(accounts["doctypes"]), landscape.TOP_DOCTYPES)
		counts = [d["doc_count"] for d in accounts["doctypes"]]
		self.assertEqual(counts, sorted(counts, reverse=True))
		self.assertIn("erpnext", data["apps"])
		self.assertEqual(get_landscape()["apps"], data["apps"])

	def test_unused_module_flagged(self):
		data = build_landscape()
		for m in data["modules"]:
			self.assertEqual(m["used"], m["doc_count"] > 0)
		unused = [m for m in data["modules"] if not m["used"]]
		self.assertTrue(unused, "demo site should have an installed but unused module")

	def test_custom_transition_becomes_handoff(self):
		mods = {m["name"]: m for m in build_landscape()["modules"]}
		self.assertIn("Accounts", mods)
		frappe.get_doc(
			{
				"doctype": "Intel Transition",
				"fingerprint": FP,
				"from_doctype": "Sales Invoice",
				"to_doctype": "Material Request",
				"kind": "Mapper",
				"active": 1,
			}
		).insert(ignore_permissions=True)
		frappe.cache.delete_value(f"{landscape.CACHE_KEY}:{frappe.local.site}")
		hand = next(
			h for h in build_landscape()["handoffs"] if FP in h["transitions"]
		)
		self.assertEqual((hand["from_module"], hand["to_module"]), ("Accounts", "Stock"))

	def test_background_doctypes_not_listed(self):
		listed = {d["name"] for m in build_landscape()["modules"] for d in m["doctypes"]}
		self.assertNotIn("Repost Item Valuation", listed)
		self.assertFalse({n for n in listed if n.startswith(("Repost ", "Process "))})
