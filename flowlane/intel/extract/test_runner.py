import json

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.extract.runner import fingerprint, run_extraction
from flowlane.intel.extract.test_hooks import HANDLER_SOURCE, fake_hooks, fake_module

PO_TO_PR = "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt"
CUSTOM = "acme_custom.events"  # not installed: fake_module serves its source

PAIRS = [
	("Material Request", "Purchase Order"),
	("Material Request", "Supplier Quotation"),
	("Material Request", "Request for Quotation"),
	("Supplier Quotation", "Purchase Order"),
	("Sales Order", "Purchase Order"),
	("Sales Order", "Material Request"),
	("Purchase Order", "Purchase Receipt"),
	("Purchase Order", "Purchase Invoice"),
	("Purchase Receipt", "Purchase Invoice"),
	("Quotation", "Sales Order"),
	("Sales Order", "Delivery Note"),
	("Sales Order", "Sales Invoice"),
	("Delivery Note", "Sales Invoice"),
]


def _get(frm, to, kind):
	return frappe.db.get_value(
		"Intel Transition",
		{"from_doctype": frm, "to_doctype": to, "kind": kind, "active": 1},
		["name", "link_child_doctype", "link_field", "requires_submitted"],
		as_dict=True,
	)


def _diff(run):
	value = frappe.db.get_value("Intel Extractor Run", run, "diff_summary")
	return json.loads(value) if isinstance(value, str) else value


class TestRunner(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.run_name = run_extraction()

	def test_fingerprint_stable(self):
		self.assertEqual(fingerprint("A", "B", "Mapper", "m"), fingerprint("A", "B", "Mapper", "m"))
		self.assertEqual(len(fingerprint("A", "B", "Mapper", "m")), 40)

	def test_known_p2p_o2c_transitions_found(self):
		for frm, to in PAIRS:
			self.assertTrue(_get(frm, to, "Mapper"), f"missing {frm} -> {to}")

	def test_po_to_pr_link_field(self):
		row = _get("Purchase Order", "Purchase Receipt", "Mapper")
		self.assertEqual(row.link_child_doctype, "Purchase Receipt Item")
		self.assertEqual(row.link_field, "purchase_order")
		self.assertEqual(row.requires_submitted, 1)

	def test_new_without_source_added(self):
		for to in ("Purchase Order", "Purchase Invoice"):
			self.assertTrue(_get("__new__", to, "Manual"))

	def test_link_spec_transitions(self):
		for frm in ("Purchase Order", "Purchase Invoice"):
			row = _get(frm, "Payment Entry", "Payment Reference")
			self.assertTrue(row)
			self.assertEqual(row.link_child_doctype, "Payment Entry Reference")

	def test_header_link_transitions_extracted(self):
		row = _get("Work Order", "Stock Entry", "Header Link")
		self.assertTrue(row)
		self.assertEqual((row.link_child_doctype, row.link_field), ("Stock Entry", "work_order"))
		# a child-table column keeps the child doctype and points the transition at its parent
		item = _get("Production Plan", "Material Request", "Header Link")
		self.assertEqual((item.link_child_doctype, item.link_field), ("Material Request Item", "production_plan"))
		for frm, to in (("Production Plan", "Work Order"), ("Work Order", "Job Card"), ("Pick List", "Stock Entry")):
			self.assertTrue(_get(frm, to, "Header Link"), f"missing {frm} -> {to}")

	def test_rerun_is_idempotent(self):
		before = frappe.db.count("Intel Transition", {"active": 1})
		run = run_extraction()
		self.assertEqual(frappe.db.count("Intel Transition", {"active": 1}), before)
		self.assertEqual(_diff(run)["added"], [])
		self.assertEqual(frappe.db.get_value("Intel Extractor Run", run, "status"), "Done")

	def test_missing_transition_deactivated(self):
		fp = fingerprint("Fake A", "Fake B", "Mapper", "fake.method")
		frappe.get_doc(
			{
				"doctype": "Intel Transition",
				"fingerprint": fp,
				"from_doctype": "Fake A",
				"to_doctype": "Fake B",
				"kind": "Mapper",
				"method": "fake.method",
				"active": 1,
			}
		).insert(ignore_permissions=True)
		run = run_extraction()
		self.assertEqual(frappe.db.get_value("Intel Transition", fp, "active"), 0)
		self.assertIn(fp, _diff(run)["removed"])

	def test_payment_reference_limited_to_valid_targets(self):
		self.assertFalse(_get("Material Request", "Payment Entry", "Payment Reference"))
		self.assertTrue(_get("Purchase Order", "Payment Entry", "Payment Reference"))
		self.assertTrue(_get("Purchase Invoice", "Payment Entry", "Payment Reference"))

	def test_list_form_mappers_get_link_fields(self):
		for frm, to in (
			("Material Request", "Purchase Order"),
			("Supplier Quotation", "Purchase Order"),
			("Sales Order", "Purchase Order"),
		):
			rows = frappe.get_all(
				"Intel Transition",
				filters={"from_doctype": frm, "to_doctype": to, "kind": "Mapper", "active": 1, "is_dynamic": 0},
				fields=["link_child_doctype", "link_field", "method"],
			)
			self.assertTrue(rows, (frm, to))
			for row in rows:
				self.assertTrue(row.link_field and row.link_child_doctype, f"{frm}->{to} {row.method}")


def _code(frm, to, **filters):
	return frappe.get_all(
		"Intel Transition",
		filters={"from_doctype": frm, "to_doctype": to, "kind": "Code", "active": 1, **filters},
		fields=["name", "app", "is_custom_app", "inferred_via", "link_child_doctype", "link_field", "method"],
	)


class TestCodeTransitions(IntegrationTestCase):
	def test_core_code_edge_not_custom(self):
		run_extraction()
		(row,) = [r for r in _code("Work Order", "BOM") if r.method.endswith(".WorkOrder.make_bom:" + r.method.rsplit(":", 1)[1])]
		self.assertEqual((row.app, row.is_custom_app, row.inferred_via), ("erpnext", 0, "Controller"))
		self.assertTrue(row.method.startswith("code:erpnext.manufacturing.doctype.work_order.work_order.WorkOrder.make_bom:"))

	def test_code_edge_deduped_against_mapper(self):
		with fake_hooks({"Sales Order": {"on_submit": ["erpnext.intel_fixture.events.make_mr"]}}), fake_module(
			HANDLER_SOURCE, "erpnext.intel_fixture.events"
		):
			run_extraction()
		# Work Order -> Stock Entry is a Header Link spec; Sales Order -> Material Request a Mapper
		self.assertEqual(_code("Work Order", "Stock Entry"), [])
		self.assertEqual(_code("Sales Order", "Material Request", is_custom_app=0), [])
		mapper = _get("Sales Order", "Material Request", "Mapper")
		self.assertFalse(frappe.db.get_value("Intel Transition", mapper.name, "overridden_by"))

	def test_custom_app_code_edge_kept_beside_mapper(self):
		with fake_hooks({"Sales Order": {"on_submit": [f"{CUSTOM}.make_mr"]}}), fake_module(HANDLER_SOURCE, CUSTOM):
			run_extraction()
		(row,) = [r for r in _code("Sales Order", "Material Request") if r.method.startswith(f"code:{CUSTOM}.")]
		self.assertEqual((row.app, row.is_custom_app, row.inferred_via), ("acme_custom", 1, "Hook:on_submit"))
		self.assertEqual((row.link_child_doctype, row.link_field), ("Material Request Item", "sales_order"))
		self.assertTrue(row.method.startswith(f"code:{CUSTOM}.make_mr:"))
		self.assertTrue(_get("Sales Order", "Material Request", "Mapper"))
		run_extraction()  # fixture hook gone: its inferred edge is deactivated (a real app's hook may remain)
		self.assertEqual([r for r in _code("Sales Order", "Material Request") if r.method.startswith(f"code:{CUSTOM}.")], [])

	def test_bad_hook_path_ignored(self):
		events = {"*": {"on_submit": ["erpnext.x.y"]}, "Sales Order": {"on_submit": ["nope.a.b", "erpnext.no.such.f", "x"]}}
		with fake_hooks(events, {"Work Order": ["erpnext.no.such.Cls", "bad"]}):
			run = run_extraction()
		self.assertEqual(frappe.db.get_value("Intel Extractor Run", run, "status"), "Done")

	def test_override_marks_original(self):
		with fake_hooks(methods={PO_TO_PR: ["flowlane.demo_fixture.overrides.make_purchase_receipt"]}):
			run_extraction()
		rows = frappe.get_all("Intel Transition", filters={"method": PO_TO_PR, "active": 1}, fields=["kind", "overridden_by"])
		self.assertTrue(rows)
		self.assertTrue(all(r.overridden_by == "flowlane.demo_fixture.overrides.make_purchase_receipt" for r in rows))
		run_extraction()  # the fixture override is gone (a real app may still override the method)
		self.assertNotEqual(
			frappe.db.get_value("Intel Transition", {"method": PO_TO_PR, "active": 1}, "overridden_by"),
			"flowlane.demo_fixture.overrides.make_purchase_receipt",
		)
