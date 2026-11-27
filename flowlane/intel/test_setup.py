from unittest.mock import patch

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

	def test_skips_catalogue_without_erpnext(self):
		with (
			patch("flowlane.intel.setup._has_erpnext", return_value=False),
			patch("flowlane.intel.catalog.seed.ensure_catalog") as seed,
			patch("flowlane.intel.setup._enqueue_extraction") as enqueue,
		):
			ensure_intel_setup()
		seed.assert_not_called()
		enqueue.assert_not_called()
		self.assertTrue(frappe.db.exists("Role", "Intel Consultant"))

	def test_catalogue_failure_does_not_break_setup(self):
		with patch("flowlane.intel.catalog.seed.ensure_catalog", side_effect=RuntimeError("boom")):
			ensure_intel_setup()
