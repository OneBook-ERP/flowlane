"""Who declares a Custom Field or Property Setter (R56a): install code and fixtures of each app, settings screens."""

import ast
import copy
import json
import os
import tempfile
import textwrap
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.stepcard import declared, fields, origin

PO = "Purchase Order"
CLIENT_SETUP = '''
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

PO_FIELDS = [
	{"fieldname": "acme_po_ref", "label": "ACME reference", "fieldtype": "Data", "insert_after": "supplier"},
]


def after_install():
	create_custom_fields({"Purchase Order": PO_FIELDS + [dict(fieldname="acme_po_lane", fieldtype="Data", insert_after="acme_po_ref")]})
	make_property_setter("Purchase Order", "supplier", "bold", 1, "Check")
'''
CLIENT_FIXTURE = [
	{"doctype": "Property Setter", "doc_type": "Purchase Order", "field_name": "order_confirmation_no", "property": "reqd", "value": "1"}
]


class TestDeclared(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("stepcard_declared")

	def tearDown(self):
		try:
			frappe.db.rollback(save_point="stepcard_declared")
		except frappe.db.OperationalError:
			frappe.db.rollback()
		frappe.clear_cache(doctype=PO)

	def _client_app(self) -> dict:
		root = tempfile.mkdtemp(prefix="acme_client_")
		os.makedirs(os.path.join(root, "fixtures"))
		with open(os.path.join(root, "setup.py"), "w") as f:
			f.write(CLIENT_SETUP)
		with open(os.path.join(root, "fixtures", "property_setter.json"), "w") as f:
			json.dump(CLIENT_FIXTURE, f)
		return declared.scan_app("acme_client", root)

	def _with_client_app(self):
		merged = copy.deepcopy(declared.index())
		declared._merge(merged, self._client_app())
		return mock.patch.object(declared, "index", return_value=merged)

	def test_hrms_company_field_is_standard(self):
		self.assertEqual(declared.field_apps("Company", "default_expense_claim_payable_account"), ["hrms"])
		if not frappe.db.exists("Custom Field", "Company-default_expense_claim_payable_account"):
			self.skipTest("hrms custom fields not installed")
		item = {i["fieldname"]: i for i in fields.field_items("Company") if not i.get("table")}["default_expense_claim_payable_account"]
		self.assertEqual((item["origin"], item.get("via")), ("Standard", "hrms"))
		self.assertEqual(item["source"]["doctype"], "Custom Field")

	def test_client_app_install_field_is_custom(self):
		part = self._client_app()
		self.assertIn(declared.field_key(PO, "acme_po_ref"), part["fields"])
		self.assertIn(declared.field_key(PO, "acme_po_lane"), part["fields"])  # dict(...) inside a list concatenation
		self.assertEqual(part["setters"][declared.setter_key(PO, "supplier", "bold")], {"acme_client": ["1"]})
		self.assertEqual(part["setters"][declared.setter_key(PO, "order_confirmation_no", "reqd")], {"acme_client": ["1"]})
		with self._with_client_app():
			# what create_custom_fields saves: system generated, no module — still the client app's field
			self.assertEqual(origin.field_origin(PO, "acme_po_ref", None, True), {"origin": "Custom", "via": "acme_client"})
			self.assertEqual(origin.setter_origin(PO, "supplier", "bold", "1", None, True, "0"), {"origin": "Custom", "via": "acme_client"})
			# fixtures import user-made records: declared by the client app all the same
			self.assertEqual(
				origin.setter_origin(PO, "order_confirmation_no", "reqd", "1", None, False, "0"), {"origin": "Custom", "via": "acme_client"}
			)
		self.assertEqual(origin.field_origin(PO, "acme_po_ref", None, True), {"origin": "Configured", "unattributed": True})

	def test_settings_driven_setter_is_configured(self):
		# Global Defaults › "Disable In Words" writes in_words.print_hide on every transaction DocType
		self.assertEqual(
			origin.setter_origin(PO, "in_words", "print_hide", "0", None, True, "1"), {"origin": "Configured", "via": "Global Defaults"}
		)
		# Print Format › "Set as default" vs the default ERPNext installs ({doctype} Classic, an f-string in a loop)
		self.assertEqual(
			origin.setter_origin(PO, None, "default_print_format", "Purchase Order Classic", None, True, ""),
			{"origin": "Standard", "via": "erpnext"},
		)
		self.assertEqual(
			origin.setter_origin(PO, None, "default_print_format", "Capex Layout", None, True, ""),
			{"origin": "Configured", "via": "Print Format"},
		)
		self.assertEqual(origin.setter_origin(PO, "supplier", "bold", "1", None, False, "0"), {"origin": "Configured"})
		self.assertEqual(origin.setter_origin(PO, "supplier", "bold", "1", None, True, "0"), {"origin": "Configured", "unattributed": True})
		self.assertEqual(origin.setter_origin(PO, "supplier", "bold", "0", None, True, "0"), {"origin": "Standard"})  # no-op

	def test_lookup_filters_are_not_declarations(self):
		code = textwrap.dedent(
			"""
			def check():
				if frappe.db.exists("Custom Field", {"dt": "Purchase Order", "fieldname": "supplier_ref"}):
					frappe.db.get_value("Property Setter", {"doc_type": "Purchase Order", "property": "hidden"})
				frappe.get_doc({"doctype": "Custom Field", "dt": "Purchase Order", "fieldname": "acme_made"}).insert()
			"""
		)
		found = declared.Declarations("/x/acme/acme/utils.py").scan(ast.parse(code))
		self.assertEqual(found["fields"], [declared.field_key(PO, "acme_made")])
		self.assertEqual(found["setters"], {})

	def test_loops_and_constants_followed(self):
		code = textwrap.dedent(
			"""
			DOCTYPES = ("Sales Order", "Purchase Order")
			def install():
				for doctype in DOCTYPES:
					name = f"{doctype} Classic"
					frappe.make_property_setter({"doctype": doctype, "property": "default_print_format", "value": name})
			"""
		)
		found = declared.Declarations("/x/acme/acme/setup/install.py").scan(ast.parse(code))
		self.assertEqual(found["setters"][declared.setter_key(PO, "", "default_print_format")], ["Purchase Order Classic"])
		# the same call inside a DocType controller is a settings site, not an install declaration
		path = os.path.join(tempfile.mkdtemp(), "doctype", "acme_settings", "acme_settings.py")
		found = declared.Declarations(path).scan(ast.parse(code))
		self.assertFalse(found["setters"])
		self.assertEqual(found["sites"][0]["via"], "Acme Settings")
