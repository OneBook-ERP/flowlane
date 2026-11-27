from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.graph.lifecycle import build_lifecycle


class TestLifecycle(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def test_lifecycle_purchase_order(self):
		data = build_lifecycle("Purchase Order")
		statuses = {s["status"]: s for s in data["statuses"]}
		plain = statuses["To Receive and Bill"]["rule_plain"]
		self.assertIn("not fully received", plain)
		self.assertIn("not fully billed", plain)
		self.assertIsNone(statuses["Draft"]["rule_raw"])
		self.assertEqual([d["value"] for d in data["docstatus"]], [0, 1, 2])
