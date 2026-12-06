import ast
import os
import tempfile

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.stepcard import pyrules
from flowlane.intel.stepcard.fields import json_path

BASE = '''
import frappe
from frappe import _
from frappe.model.document import Document


class Base(Document):
	def validate(self):
		if not self.supplier:
			frappe.throw(_("Supplier is required"))

	def check_qty(self):
		if self.qty > 10:
			pass
		else:
			frappe.throw(_("Qty {0} too low").format(self.qty))

	def on_submit(self):
		frappe.throw("base submit")
'''
CHILD = '''
from fixture_pkg.base import Base


class Child(Base):
	def validate(self):
		super().validate()
		self.check_qty()

	def on_submit(self):
		pass
'''


def _fn(source: str):
	return ast.parse(source).body[0]


class TestPyRules(IntegrationTestCase):
	def _files(self):
		folder = tempfile.mkdtemp()
		paths = {}
		for name, text in (("base", BASE), ("child", CHILD)):
			paths[name] = os.path.join(folder, f"{name}.py")
			with open(paths[name], "w") as f:
				f.write(text)
		return paths

	def test_throw_condition_and_inheritance(self):
		paths = self._files()
		chain = pyrules.ClassChain(paths["child"], "Child", resolve={"fixture_pkg.base": paths["base"]}.get)
		self.assertEqual([c.name for c in chain.classes], ["Child", "Base"])  # frappe's Document is not resolved
		rules = {r.message: r for r in chain.rules()}
		self.assertEqual(set(rules), {"Supplier is required", "Qty {0} too low"})  # base on_submit dropped: no super()
		required = rules["Supplier is required"]
		self.assertEqual((required.condition, required.plain), ("not self.supplier", "supplier is not set"))
		self.assertEqual(required.events, ["validate"])
		self.assertEqual(required.owner_class, "Base")
		low = rules["Qty {0} too low"]
		self.assertEqual(low.condition, "not (self.qty > 10)")
		self.assertEqual(low.plain, "not (qty > 10)")
		self.assertEqual(low.events, ["validate"])  # reached from Child.validate through self.check_qty()
		self.assertEqual(low.method, "Base.check_qty")

	def test_other_app_base_not_followed(self):
		paths = self._files()
		document = os.path.join(frappe.get_app_path("frappe"), "model", "document.py")
		resolve = {"fixture_pkg.base": paths["base"], "frappe.model.document": document}.get
		chain = pyrules.ClassChain(paths["child"], "Child", resolve=resolve)
		self.assertNotIn("Document", [c.name for c in chain.classes])

	def test_msgprint_raise_exception_and_raise_error(self):
		fn = _fn(
			"""
def check(self):
	frappe.msgprint("just info")
	frappe.msgprint(_("Blocked"), raise_exception=1)
	msgprint("Also blocked", "Title", True)
	frappe.msgprint("not blocking", raise_exception=False)
	if self.rate < 0:
		raise frappe.ValidationError(_("Negative rate"))
	try:
		pass
	except Exception as e:
		raise e
	raise MyCustomError("custom")
"""
		)
		rules = pyrules.rules_in_function(fn, "check")
		self.assertEqual(
			[(r.kind, r.message) for r in rules],
			[
				("msgprint", "Blocked"),
				("msgprint", "Also blocked"),
				("raise", "ValidationError: Negative rate"),
				("raise", "MyCustomError: custom"),
			],
		)
		self.assertEqual(rules[2].condition, "self.rate < 0")

	def test_message_literal_unwrapped(self):
		fn = _fn(
			"""
def check(self, msg):
	frappe.throw(_("Row {0}: bad").format(1))
	frappe.throw(f"Item {self.item} missing")
	frappe.throw("Total %s too high" % self.total)
	frappe.throw(msg)
	throw(msg=_("Keyword message"))
"""
		)
		self.assertEqual(
			[r.message for r in pyrules.rules_in_function(fn, "check")],
			["Row {0}: bad", "Item {…} missing", "Total %s too high", "{msg}", "Keyword message"],
		)

	def test_plain_english_for_simple_field_checks(self):
		fn = _fn(
			"""
def check(self):
	if self.grand_total > 5000:
		frappe.throw("too big")
	if self.get("project"):
		frappe.throw("project set")
	if self.items and len(self.items) > 3:
		frappe.throw("too many")
"""
		)
		labels = {"grand_total": "Grand Total", "project": "Project"}
		rules = pyrules.rules_in_function(fn, "check", lambda f: labels.get(f, f))
		self.assertEqual([r.plain for r in rules], ["Grand Total > 5000", "Project is set", None])
		self.assertEqual(rules[2].condition, "self.items and len(self.items) > 3")

	def test_purchase_order_controller_rules(self):
		rules = pyrules.controller_rules("Purchase Order", json_path("Purchase Order"))
		self.assertGreater(len(rules), 20)
		self.assertEqual({r["origin"] for r in rules}, {"Standard"})
		files = {r["source"]["file"] for r in rules}
		self.assertTrue(any(f.endswith("purchase_order/purchase_order.py") for f in files))
		self.assertTrue(any(f.endswith("controllers/buying_controller.py") for f in files))
		self.assertFalse(any(f.startswith("frappe/") for f in files))
		self.assertTrue(any("validate" in r.get("events", []) for r in rules))
		self.assertTrue(all(r["message"] is not None and r["source"].get("line") for r in rules))

	def test_server_script_rules_and_created_docs(self):
		frappe.db.savepoint("stepcard_ss")
		try:
			frappe.get_doc(
				{
					"doctype": "Server Script",
					"name": "_Test Intel SC Script",
					"__newname": "_Test Intel SC Script",
					"script_type": "DocType Event",
					"reference_doctype": "Purchase Order",
					"doctype_event": "Before Submit",
					"script": 'if doc.grand_total > 500000 and not doc.project:\n\tfrappe.throw("Big orders need a project")\n'
					'todo = frappe.get_doc({"doctype": "ToDo", "description": doc.name})\ntodo.insert()\n',
				}
			).insert(ignore_permissions=True)
			found = pyrules.server_script_items("Purchase Order")
			rule = next(r for r in found["rules"] if r["method"] == "_Test Intel SC Script")
			self.assertEqual(rule["message"], "Big orders need a project")
			self.assertEqual(rule["condition"], "doc.grand_total > 500000 and (not doc.project)")
			self.assertEqual(rule["events"], ["Before Submit"])
			self.assertEqual(rule["source"]["line"], 2)
			self.assertEqual(rule["origin"], "Configured")
			self.assertNotIn("disabled", rule)
			frappe.db.set_value("Server Script", "_Test Intel SC Script", "disabled", 1)
			off = next(r for r in pyrules.server_script_items("Purchase Order")["rules"] if r["method"] == "_Test Intel SC Script")
			self.assertEqual(off["disabled"], 1)  # still listed, flagged
			created = [c for c in found["created"] if c["key"].startswith("created:server_script:_Test Intel SC Script")]
			self.assertEqual([c["to_doctype"] for c in created], ["ToDo"])
		finally:
			frappe.db.rollback(save_point="stepcard_ss")
