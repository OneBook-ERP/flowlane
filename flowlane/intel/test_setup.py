import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.setup import INTEL_ROLES, ensure_intel_setup


class TestIntelSetup(IntegrationTestCase):
	def test_roles_created(self):
		ensure_intel_setup()
		for role in ("Intel Consultant", "Intel Approver", "Process Analyst", "Lane Manager"):
			self.assertTrue(frappe.db.exists("Role", role), role)

	def test_idempotent(self):
		ensure_intel_setup()
		before = frappe.db.count("Role", {"name": ["in", list(INTEL_ROLES)]})
		ensure_intel_setup()
		self.assertEqual(frappe.db.count("Role", {"name": ["in", list(INTEL_ROLES)]}), before)

	def test_capture_off_by_default(self):
		settings = frappe.get_single("Intel Settings")
		self.assertEqual(int(settings.enable_event_capture), 0)
