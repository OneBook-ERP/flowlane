import os
import tempfile
import unittest
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.extract import hooks
from flowlane.intel.extract.handbuilt import parse
from flowlane.intel.extract.mappers import iter_modules

FIXTURE = "erpnext.intel_fixture.events"
HANDLER_SOURCE = '''
def make_mr(doc, method=None):
	mr = frappe.new_doc("Material Request")
	mr.append("items", {"sales_order": doc.name})
	mr.insert()
'''


def fake_hooks(doc_events=None, doctype_classes=None, methods=None):
	real = frappe.get_hooks
	extra = {
		"doc_events": doc_events or {},
		"override_doctype_class": doctype_classes or {},
		"override_whitelisted_methods": methods or {},
	}

	def get_hooks(hook=None, *args, **kwargs):
		return extra[hook] if hook in extra else real(hook, *args, **kwargs)

	return mock.patch.object(hooks.frappe, "get_hooks", side_effect=get_hooks)


def fake_module(source: str, dotted: str = FIXTURE):
	real = hooks._module_tree
	return mock.patch.object(
		hooks, "_module_tree", side_effect=lambda d, files: (parse(source), "events.py") if d == dotted else real(d, files)
	)


class TestHooks(IntegrationTestCase):
	def test_hook_handler_edge(self):
		with fake_hooks({"Sales Order": {"on_submit": [f"{FIXTURE}.make_mr"]}}), fake_module(HANDLER_SOURCE):
			((app, hit),) = hooks.handler_hits()
		self.assertEqual(app, "erpnext")
		self.assertEqual((hit.from_doctype, hit.to_doctype, hit.via), ("Sales Order", "Material Request", "Hook:on_submit"))
		self.assertEqual(hit.link_field, "items.sales_order")

	def test_bad_hook_paths_skipped(self):
		events = {
			"*": {"on_submit": ["erpnext.x.y"]},
			"Sales Order": {"on_submit": ["no_such_app.events.f", "erpnext.no.such.module.f", "nodots", f"{FIXTURE}.missing"]},
		}
		with fake_hooks(events), fake_module(HANDLER_SOURCE):
			self.assertEqual(hooks.handler_hits(), [])

	def test_tuple_keys_expand(self):
		with fake_hooks({("Sales Order", "Quotation"): {"validate": "erpnext.a.b"}}):
			self.assertEqual({t.doctype for t in hooks.handler_targets()}, {"Sales Order", "Quotation"})

	def test_doctype_override_class_scanned(self):
		source = '''
class CustomWO(WorkOrder):
	def on_submit(self):
		frappe.get_doc({"doctype": "Job Card", "work_order": self.name}).insert()

class Other(Document):
	def on_submit(self):
		frappe.new_doc("Task").insert()
'''
		with fake_hooks(doctype_classes={"Work Order": ["erpnext.intel_fixture.events.CustomWO"]}), fake_module(source):
			((app, hit),) = hooks.override_hits()
		self.assertEqual((hit.from_doctype, hit.to_doctype, hit.link_field), ("Work Order", "Job Card", "work_order"))

	def test_method_overrides_last_wins(self):
		with fake_hooks(methods={"a.b.c": ["x.one", "y.two"]}):
			self.assertEqual(hooks.method_overrides(), {"a.b.c": "y.two"})


class TestSkipDirs(unittest.TestCase):
	def test_skip_dirs(self):
		with tempfile.TemporaryDirectory() as root:
			app = os.path.join(root, "flowlane")
			for folder in ("patches", "tests", "demo", "node_modules", "__pycache__", "intel", "ok"):
				os.makedirs(os.path.join(app, folder))
				open(os.path.join(app, folder, "m.py"), "w").close()
			for name in ("test_x.py", "keep.py"):
				open(os.path.join(app, name), "w").close()
			found = sorted(module for _path, module in iter_modules(app))
		self.assertEqual(found, ["flowlane.keep", "flowlane.ok.m"])


class TestCodeEdges(IntegrationTestCase):
	def test_whitelisted_code_row_marked_by_override(self):
		from flowlane.intel.extract.code_edges import mark_overrides

		seen = {
			"w": {"kind": "Code", "method": "code:a.b.make:12", "inferred_via": "Whitelisted"},
			"f": {"kind": "Code", "method": "code:a.b.make:30", "inferred_via": "Function"},
		}
		with fake_hooks(methods={"a.b.make": ["z.make"]}):
			mark_overrides(seen)
		self.assertEqual((seen["w"]["overridden_by"], seen["f"]["overridden_by"]), ("z.make", None))

	def test_child_and_single_doctypes_never_edge_ends(self):
		from flowlane.intel.extract.code_edges import add_code_edges
		from flowlane.intel.extract.handbuilt import CodeHit
		from flowlane.intel.extract.runner import _put

		def hit(frm, to):
			return CodeHit(frm, to, "m.f", "f", "f.py", 1, None, "Function", False)

		seen: dict = {}
		pairs = [("Stock Settings", "Item Price"), ("Sales Order Item", "Material Request"), ("Project", "Task")]
		add_code_edges(seen, _put, [("demo_app", hit(*p)) for p in pairs])
		self.assertEqual([(r["from_doctype"], r["to_doctype"]) for r in seen.values()], [("Project", "Task")])
