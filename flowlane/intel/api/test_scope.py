import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.api.scope import allowed_companies
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company

USER = "intel-scope-t@example.com"


class TestScope(IntegrationTestCase):
	def setUp(self):
		ensure_test_company()
		if not frappe.db.exists("User", USER):
			frappe.get_doc({"doctype": "User", "email": USER, "first_name": "scope", "send_welcome_email": 0}).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)

	def permit(self, **kw):
		frappe.get_doc({"doctype": "User Permission", "user": USER, "allow": "Company", "for_value": TEST_COMPANY, **kw}).insert(ignore_permissions=True)
		frappe.clear_cache(user=USER)

	def test_no_permission_is_unrestricted(self):
		self.assertIsNone(allowed_companies(USER))

	def test_permission_for_other_doctypes_only_is_unrestricted(self):
		self.permit(apply_to_all_doctypes=0, applicable_for="Sales Invoice")
		self.assertIsNone(allowed_companies(USER))

	def test_permission_for_all_doctypes_restricts(self):
		self.permit(apply_to_all_doctypes=1)
		self.assertEqual(allowed_companies(USER), [TEST_COMPANY])

	def test_permission_applicable_to_pack_restricts(self):
		self.permit(apply_to_all_doctypes=0, applicable_for="Intel Signed Pack")
		self.assertEqual(allowed_companies(USER), [TEST_COMPANY])
