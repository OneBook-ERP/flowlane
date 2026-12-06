from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.stepcard import fields, origin

PO = "Purchase Order"


class TestStepCardFields(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("stepcard_fields")

	def tearDown(self):
		try:
			frappe.db.rollback(save_point="stepcard_fields")
		except frappe.db.OperationalError:
			frappe.db.rollback()  # a Custom Field's DDL committed and dropped the savepoint
		frappe.clear_cache(doctype=PO)

	def _by_field(self, doctype=PO, table=None):
		return {i["fieldname"]: i for i in fields.field_items(doctype) if i.get("table") == table}

	def test_standard_json_read_from_disk(self):
		std = fields.standard_json(PO)
		self.assertTrue(std["path"].endswith("erpnext/buying/doctype/purchase_order/purchase_order.json"))
		self.assertEqual(std["app"], "erpnext")
		self.assertIn("supplier", std["fields"])
		self.assertGreater(std["lines"]["supplier"], 1)
		item = self._by_field()["supplier"]
		self.assertEqual(item["origin"], "Standard")
		self.assertEqual(item["source"]["file"], "erpnext/erpnext/buying/doctype/purchase_order/purchase_order.json")
		self.assertEqual(item["source"]["line"], std["lines"]["supplier"])
		self.assertTrue(item["mandatory"])

	def test_property_setter_change_from_disk(self):
		ps = frappe.get_doc(
			{
				"doctype": "Property Setter",
				"doctype_or_field": "DocField",
				"doc_type": PO,
				"field_name": "order_confirmation_no",
				"property": "reqd",
				"property_type": "Check",
				"value": "1",
				"is_system_generated": 0,
			}
		).insert(ignore_permissions=True)
		frappe.clear_cache(doctype=PO)
		by_field = self._by_field()
		item = by_field["order_confirmation_no"]
		self.assertTrue(item["mandatory"])
		self.assertEqual(item["origin"], "Standard")  # the field itself ships with ERPNext
		change = item["changes"][0]
		self.assertEqual((change["property"], change["from"], change["to"]), ("reqd", "0", "1"))
		self.assertEqual(change["origin"], "Configured")
		self.assertEqual(change["source"]["name"], ps.name)
		# a setter ERPNext installs itself (system generated) is Standard
		installed = frappe.db.get_value(
			"Property Setter", {"doc_type": PO, "doctype_or_field": "DocField", "is_system_generated": 1}, ["field_name", "name"], as_dict=True
		)
		if installed:
			changes = by_field[installed.field_name]["changes"]
			self.assertEqual({c["origin"] for c in changes if c["source"]["name"] == installed.name}, {"Standard"})

	def test_custom_field_user_made_is_configured(self):
		field = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": PO,
				"fieldname": "intel_sc_probe",
				"fieldtype": "Data",
				"label": "Intel SC Probe",
				"insert_after": "supplier",
				"reqd": 1,
				"is_system_generated": 0,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(self._drop_field, field.name)
		frappe.clear_cache(doctype=PO)
		item = self._by_field()["intel_sc_probe"]
		self.assertEqual(item["origin"], "Configured")
		self.assertEqual(item["source"]["doctype"], "Custom Field")
		self.assertEqual(item["source"]["name"], field.name)
		self.assertIn("modified", item["source"])
		self.assertEqual(item["insert_after"], "supplier")
		self.assertTrue(item["mandatory"])

	def _drop_field(self, name):
		frappe.delete_doc("Custom Field", name, force=True)
		frappe.db.commit()
		frappe.clear_cache(doctype=PO)

	def test_system_generated_field_is_standard(self):
		self.assertEqual(origin.record_tag(None, True), "Standard")
		self.assertEqual(origin.record_tag(None, False), "Configured")
		with mock.patch.object(origin, "module_app", return_value="intel_custom_demo"):
			self.assertEqual(origin.record_tag("Intel Custom Demo", True), "Custom")
			self.assertEqual(origin.record_tag("Intel Custom Demo", False), "Custom")
		with mock.patch.object(origin, "module_app", return_value="erpnext"):
			self.assertEqual(origin.record_tag("Buying", False), "Configured")

	def test_child_table_fields_grouped(self):
		rows = {i["fieldname"]: i for i in fields.field_items(PO) if i.get("table") == "Purchase Order Item"}
		self.assertEqual(rows["item_code"]["table_field"], "items")
		self.assertTrue(rows["item_code"]["mandatory"])
		self.assertNotIn("base_net_rate", rows)  # computed, standard, not a list column: left out of the card
		header = self._by_field()
		self.assertIn("base_net_total", header)  # header fields are all listed; the view filters them

	def test_doctype_level_changes(self):
		changes = {c["property"]: c for c in fields.doctype_changes(PO)}
		if "default_print_format" in changes:
			self.assertEqual(changes["default_print_format"]["origin"], "Standard")
