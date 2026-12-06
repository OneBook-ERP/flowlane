import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.stepcard import config, fields

PO = "Purchase Order"


class TestStepCardConfig(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("stepcard_config")

	def tearDown(self):
		frappe.db.rollback(save_point="stepcard_config")

	def test_notification_recipients(self):
		doc = frappe.get_doc(
			{
				"doctype": "Notification",
				"__newname": "_Test Intel SC Notification",
				"subject": "Big PO {{ doc.name }}",
				"document_type": PO,
				"event": "Submit",
				"channel": "Email",
				"condition": "doc.grand_total > 100000",
				"message": "Please review",
				"enabled": 1,
				"recipients": [
					{"receiver_by_role": "Purchase Manager"},
					{"receiver_by_document_field": "owner", "cc": "a@example.com\nb@example.com"},
				],
			}
		).insert(ignore_permissions=True)
		item = next(n for n in config.notifications(PO) if n["name"] == doc.name)
		self.assertEqual(item["event"], "Submit")
		self.assertEqual(item["condition"], "doc.grand_total > 100000")
		self.assertEqual(item["recipients"], ["role Purchase Manager", "field owner + 2 cc"])
		self.assertEqual(item["origin"], "Configured")
		self.assertEqual(item["source"]["doctype"], "Notification")

	def test_webhook_host_only(self):
		doc = frappe.get_doc(
			{
				"doctype": "Webhook",
				"__newname": "_Test Intel SC Webhook",
				"webhook_doctype": PO,
				"webhook_docevent": "on_submit",
				"request_url": "https://hooks.example.com/path/abc?token=secret",
				"request_structure": "Form URL-Encoded",
				"webhook_data": [{"fieldname": "name", "key": "name"}],
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		item = next(w for w in config.webhooks(PO) if w["name"] == doc.name)
		self.assertEqual(item["target"], "POST hooks.example.com")
		self.assertNotIn("secret", str(item))

	def test_user_permission_fields(self):
		frappe.get_doc(
			{"doctype": "User Permission", "user": "Administrator", "allow": "Currency", "for_value": "INR", "apply_to_all_doctypes": 1}
		).insert(ignore_permissions=True)
		items = {i["fieldname"]: i for i in config.user_permission_fields(PO)}
		self.assertEqual(items["currency"]["target"], "Currency")
		self.assertNotIn("users", items["currency"])  # how many users is data, not design (R59a)
		self.assertEqual(items["currency"]["origin"], "Configured")

	def test_naming_series_options(self):
		naming = config.naming(PO, fields.doctype_changes(PO))
		self.assertEqual(naming["autoname"], "naming_series:")
		self.assertTrue(any(s.startswith("PUR-ORD-") for s in naming["series"]))

	def test_assignment_rule_users_and_condition(self):
		doc = frappe.get_doc(
			{
				"doctype": "Assignment Rule",
				"__newname": "_Test Intel SC Assign",
				"assignment_days": [{"day": d} for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")],
				"document_type": PO,
				"priority": 1,
				"rule": "Round Robin",
				"assign_condition": "grand_total > 100000",
				"description": "Big orders",
				"users": [{"user": "Administrator"}],
			}
		).insert(ignore_permissions=True)
		item = next(a for a in config.assignment_rules(PO) if a["name"] == doc.name)
		self.assertEqual(item["condition"], "grand_total > 100000")
		self.assertEqual(item["users"], ["Administrator"])
		self.assertEqual(item["rule"], "Round Robin")

	def test_perms_and_workflow(self):
		perms = config.perms(PO)
		roles = {r["role"] for r in perms["rows"]}
		self.assertIn("Purchase User", roles)
		self.assertIn(perms["rows"][0]["origin"], ("Standard", "Configured"))
		flow = config.workflow(PO)
		if flow:
			self.assertEqual(flow["origin"], "Configured")
			self.assertEqual(flow["source"]["doctype"], "Workflow")
