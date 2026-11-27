import unittest

from flowlane.intel.extract.mappers import scan_source

MOD = "erpnext.buying.doctype.purchase_order.purchase_order"

PO_TO_PR = '''
@frappe.whitelist()
def make_purchase_receipt(source_name, target_doc=None):
	doc = get_mapped_doc(
		"Purchase Order",
		source_name,
		{
			"Purchase Order": {
				"doctype": "Purchase Receipt",
				"field_map": {"supplier_warehouse": "supplier_warehouse"},
				"validation": {
					"docstatus": ["=", 1],
				},
			},
			"Purchase Order Item": {
				"doctype": "Purchase Receipt Item",
				"field_map": {
					"name": "purchase_order_item",
					"parent": "purchase_order",
					"bom": "bom",
				},
				"postprocess": update_item,
				"condition": lambda doc: abs(doc.received_qty) < abs(doc.qty)
				and doc.delivered_by_supplier != 1
				and select_item(doc),
			},
			"Purchase Taxes and Charges": {"doctype": "Purchase Taxes and Charges", "reset_value": True},
		},
		target_doc,
		set_missing_values,
	)
	return doc
'''

PO_TO_PI = '''
def get_mapped_purchase_invoice(source_name, target_doc=None):
	fields = {
		"Purchase Order": {
			"doctype": "Purchase Invoice",
			"field_map": {"party_account_currency": "party_account_currency"},
			"validation": {"docstatus": ["=", 1]},
		},
		"Purchase Order Item": {
			"doctype": "Purchase Invoice Item",
			"field_map": {"name": "po_detail", "parent": "purchase_order"},
			"postprocess": update_item,
			"condition": lambda doc: doc.qty > 0,
		},
	}
	doc = get_mapped_doc("Purchase Order", source_name, fields, target_doc, postprocess)
	return doc
'''

DYNAMIC = '''
def make_it(dt, source_name):
	return get_mapped_doc(dt, source_name, {"X": {"doctype": "Y"}})
'''

NESTED = '''
def outer(source_name):
	def inner():
		return frappe.model.mapper.get_mapped_doc(
			"Sales Order", source_name, {"Sales Order": {"doctype": "Delivery Note"}}
		)
	return inner()
'''

HEADER_ONLY = '''
def make_x(source_name):
	return get_mapped_doc(
		"Quotation", source_name, {"Quotation": {"doctype": "Sales Order"}}
	)
'''

DYN_TARGET = '''
def make_order(source_name):
	return get_mapped_doc("Blanket Order", source_name, {"Blanket Order": {"doctype": target_dt}})
'''

DYN_SOURCE_CHILD_FIRST = '''
def make_return(dt, source_name):
	return get_mapped_doc(dt, source_name, {"Payment Schedule": {"doctype": "Payment Schedule"}})
'''

SUBSCRIPT = '''
def make_delivery_note(source_name):
	mapper = {"Sales Order": {"doctype": "Delivery Note"}}
	mapper["Sales Order Item"] = {
		"doctype": "Delivery Note Item",
		"field_map": {"parent": "against_sales_order"},
	}
	return get_mapped_doc("Sales Order", source_name, mapper)
'''

LIST_FIELD_MAP = '''
def make_purchase_order(source_name, target_doc=None):
	return get_mapped_doc("Material Request", source_name, {
		"Material Request": {"doctype": "Purchase Order", "validation": {"docstatus": ["=", 1]}},
		"Material Request Item": {
			"doctype": "Purchase Order Item",
			"field_map": [["name", "material_request_item"], ["parent", "material_request"]],
		},
	})
'''


class TestMappers(unittest.TestCase):
	def test_literal_mapping(self):
		(hit,) = scan_source(PO_TO_PR, MOD, "po.py")
		self.assertEqual(hit.from_doctype, "Purchase Order")
		self.assertEqual(hit.to_doctype, "Purchase Receipt")
		self.assertEqual(hit.link_child_doctype, "Purchase Receipt Item")
		self.assertEqual(hit.link_field, "purchase_order")
		self.assertIs(hit.requires_submitted, True)
		self.assertIs(hit.partial_allowed, True)
		self.assertIs(hit.is_dynamic, False)
		self.assertTrue(hit.method.endswith(".make_purchase_receipt"))
		self.assertEqual(hit.source_file, "po.py")
		self.assertGreater(hit.source_line, 0)

	def test_resolves_mapping_dict_from_local_variable(self):
		(hit,) = scan_source(PO_TO_PI, MOD, "po.py")
		self.assertEqual(hit.from_doctype, "Purchase Order")
		self.assertEqual(hit.to_doctype, "Purchase Invoice")
		self.assertEqual(hit.link_field, "purchase_order")
		self.assertFalse(hit.is_dynamic)

	def test_dynamic_source_flagged(self):
		(hit,) = scan_source(DYNAMIC, MOD, "x.py")
		self.assertIs(hit.is_dynamic, True)
		self.assertIsNone(hit.from_doctype)

	def test_nested_function_reports_outer_method(self):
		(hit,) = scan_source(NESTED, MOD, "x.py")
		self.assertEqual(hit.method, MOD + ".outer")
		self.assertEqual(hit.to_doctype, "Delivery Note")

	def test_no_parent_map_gives_no_link_field(self):
		(hit,) = scan_source(HEADER_ONLY, MOD, "x.py")
		self.assertIsNone(hit.link_field)
		self.assertIsNone(hit.link_child_doctype)
		self.assertFalse(hit.requires_submitted)
		self.assertFalse(hit.partial_allowed)

	def test_non_literal_target_is_dynamic(self):
		(hit,) = scan_source(DYN_TARGET, MOD, "x.py")
		self.assertEqual(hit.from_doctype, "Blanket Order")
		self.assertIsNone(hit.to_doctype)
		self.assertIs(hit.is_dynamic, True)

	def test_unknown_source_does_not_guess_header(self):
		(hit,) = scan_source(DYN_SOURCE_CHILD_FIRST, MOD, "x.py")
		self.assertIsNone(hit.from_doctype)
		self.assertIsNone(hit.to_doctype)
		self.assertIs(hit.is_dynamic, True)

	def test_subscript_assignment_folded_into_mapping(self):
		(hit,) = scan_source(SUBSCRIPT, MOD, "x.py")
		self.assertEqual(hit.to_doctype, "Delivery Note")
		self.assertEqual(hit.link_field, "against_sales_order")
		self.assertEqual(hit.link_child_doctype, "Delivery Note Item")
		self.assertFalse(hit.is_dynamic)

	def test_list_form_field_map_gives_link_field(self):
		(hit,) = scan_source(LIST_FIELD_MAP, MOD, "x.py")
		self.assertEqual(hit.link_child_doctype, "Purchase Order Item")
		self.assertEqual(hit.link_field, "material_request")
