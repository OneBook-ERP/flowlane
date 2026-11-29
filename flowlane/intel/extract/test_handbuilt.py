import json
import os
import tempfile
import unittest

from flowlane.intel.extract.handbuilt import controller_doctype_for, scan_function, scan_source

MOD = "erpnext.manufacturing.doctype.work_order.work_order"

CONTROLLER = '''
class WorkOrder(Document):
	def make_entry(self):
		se = frappe.new_doc("Stock Entry")
		se.work_order = self.name
		se.insert()
'''

GET_DOC_DICT = '''
class WorkOrder(Document):
	def on_submit(self):
		frappe.get_doc({"doctype": "Job Card", "work_order": self.name}).insert()
		frappe.get_doc(dict(doctype="Quality Inspection")).insert()
'''

WHITELISTED = '''
@frappe.whitelist()
def make_dn(source_name):
	so = frappe.get_doc("Sales Order", source_name)
	dn = frappe.new_doc("Delivery Note")
	return dn
'''

UTILITY = '''
def make_note(text):
	note = frappe.new_doc("Note")
	note.title = text
	return note
'''

CHILD_APPEND = '''
def make_mr(source_name):
	so = frappe.get_doc("Sales Order", source_name)
	mr = frappe.new_doc("Material Request")
	for item in so.items:
		mr.append("items", {"item_code": item.item_code, "sales_order": so.name})
	mr.insert()
'''

SELF_TARGET = '''
class SalesOrder(Document):
	def copy_me(self):
		frappe.new_doc("Sales Order").insert()
'''

HOOK = '''
def make_mr_for_custom(doc, method=None):
	if doc.customer != "X":
		return
	_build(doc)

def _build(so):
	mr = frappe.new_doc("Material Request")
	row = mr.append("items", {})
	row.sales_order = so.name
	mr.insert()
'''


class TestHandbuilt(unittest.TestCase):
	def test_new_doc_in_controller(self):
		(hit,) = scan_source(CONTROLLER, MOD, "wo.py", controller_doctype="Work Order")
		self.assertEqual((hit.from_doctype, hit.to_doctype, hit.via), ("Work Order", "Stock Entry", "Controller"))
		self.assertEqual(hit.method, MOD + ".WorkOrder.make_entry")
		self.assertEqual(hit.function, "make_entry")
		self.assertEqual(hit.source_line, 4)
		self.assertFalse(hit.is_whitelisted)

	def test_get_doc_dict_target(self):
		hits = scan_source(GET_DOC_DICT, MOD, "wo.py", controller_doctype="Work Order")
		self.assertEqual([h.to_doctype for h in hits], ["Job Card", "Quality Inspection"])
		self.assertEqual(hits[0].link_field, "work_order")
		self.assertIsNone(hits[1].link_field)

	def test_source_from_get_doc_in_whitelisted(self):
		(hit,) = scan_source(WHITELISTED, MOD, "so.py")
		self.assertEqual((hit.from_doctype, hit.to_doctype), ("Sales Order", "Delivery Note"))
		self.assertEqual(hit.via, "Whitelisted")
		self.assertTrue(hit.is_whitelisted)

	def test_unknown_source_skipped(self):
		self.assertEqual(scan_source(UTILITY, MOD, "u.py"), [])
		# a controller method outside a known doctype module has no source either
		self.assertEqual(scan_source(CONTROLLER, MOD, "wo.py"), [])

	def test_link_field_header(self):
		(hit,) = scan_source(CONTROLLER, MOD, "wo.py", controller_doctype="Work Order")
		self.assertEqual(hit.link_field, "work_order")

	def test_link_field_child_append(self):
		(hit,) = scan_source(CHILD_APPEND, MOD, "so.py")
		self.assertEqual((hit.via, hit.link_field), ("Function", "items.sales_order"))

	def test_self_target_ignored(self):
		self.assertEqual(scan_source(SELF_TARGET, MOD, "so.py", controller_doctype="Sales Order"), [])

	def test_scan_function_follows_one_level(self):
		(hit,) = scan_function(HOOK, "app.events", "events.py", "make_mr_for_custom", "Sales Order", "Hook:on_submit")
		self.assertEqual((hit.from_doctype, hit.to_doctype, hit.via), ("Sales Order", "Material Request", "Hook:on_submit"))
		self.assertEqual(hit.link_field, "items.sales_order")
		self.assertEqual(hit.method, "app.events._build")
		self.assertEqual(scan_function(HOOK, "app.events", "events.py", "missing", "Sales Order", "Hook:on_submit"), [])

	def test_syntax_error_gives_no_hits(self):
		self.assertEqual(scan_source("def broken(:\n", MOD, "x.py"), [])

	def test_controller_doctype_for(self):
		with tempfile.TemporaryDirectory() as root:
			folder = os.path.join(root, "app", "doctype", "work_order")
			os.makedirs(folder)
			with open(os.path.join(folder, "work_order.json"), "w") as f:
				json.dump({"name": "Work Order", "doctype": "DocType"}, f)
			self.assertEqual(controller_doctype_for(os.path.join(folder, "work_order.py")), "Work Order")
			self.assertIsNone(controller_doctype_for(os.path.join(folder, "utils.py")))
			self.assertIsNone(controller_doctype_for(os.path.join(root, "app", "x.py")))


KEYWORD_AND_ANNOTATED = '''
class WorkOrder(Document):
	def make(self):
		frappe.get_doc(doctype="Job Card", work_order=self.name).insert()
		se: Document = frappe.new_doc("Stock Entry")
		se.work_order = self.name
'''

TWO_FETCHES = '''
def make_mr(item_code, so_name):
	item = frappe.get_cached_doc("Item", item_code)
	so = frappe.get_doc("Sales Order", so_name)
	mr = frappe.new_doc("Material Request")
	mr.append("items", {"item_code": item.item_code, "sales_order": so.name})
'''

UNPASSED = '''
def on_submit(doc, /, method=None):
	_log()
	_raise(doc)

def _log():
	frappe.new_doc("Comment").insert()

def _raise(so):
	frappe.new_doc("Material Request").insert()
'''


class TestHandbuiltForms(unittest.TestCase):
	def test_keyword_get_doc_and_annotated_target(self):
		hits = scan_source(KEYWORD_AND_ANNOTATED, MOD, "wo.py", controller_doctype="Work Order")
		self.assertEqual([(h.to_doctype, h.link_field) for h in hits], [("Job Card", "work_order"), ("Stock Entry", "work_order")])

	def test_fetched_source_prefers_the_one_whose_name_is_written(self):
		(hit,) = scan_source(TWO_FETCHES, MOD, "x.py")
		self.assertEqual((hit.from_doctype, hit.link_field), ("Sales Order", "items.sales_order"))

	def test_callee_not_given_the_document_is_skipped(self):
		hits = scan_function(UNPASSED, "app.events", "e.py", "on_submit", "Sales Order", "Hook:on_submit")
		self.assertEqual([h.to_doctype for h in hits], ["Material Request"])

	def test_target_text_prefilter_matches_every_scanned_form(self):
		from flowlane.intel.extract.handbuilt import TARGET_TEXT

		for source in (CONTROLLER, GET_DOC_DICT, KEYWORD_AND_ANNOTATED, "x = frappe.get_doc(\n\t{\n'doctype': 'A'})"):
			self.assertTrue(TARGET_TEXT.search(source), source)
		self.assertIsNone(TARGET_TEXT.search('doc = frappe.get_doc("Sales Order", name)\ndoctype = "X"'))
