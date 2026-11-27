import json

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.design.generate import _is_configured, apply_variants, generate_tobe
from flowlane.intel.design.guard import intel_write

CYCLE = "P2P"
COMPANY = "Demo Trading Co"


class TestGenerate(IntegrationTestCase):
	def setUp(self):
		self._committed = False
		self.addCleanup(self._cleanup)
		self.map = generate_tobe(CYCLE, COMPANY)

	def _cleanup(self):
		# LIFO: runs after any in-test cleanup that had to commit (DDL commits implicitly)
		frappe.db.rollback()
		with intel_write():
			for doctype in ("Intel Rule", "Intel Role Matrix Row", "Flowlane Map Step"):
				for name in frappe.get_all(doctype, filters={"process_map": ["in", self._maps()]}, pluck="name"):
					frappe.delete_doc(doctype, name, force=True, ignore_missing=True)
			for name in self._maps():
				frappe.delete_doc("Flowlane Process Map", name, force=True, ignore_missing=True)
		if self._committed:
			frappe.db.commit()

	def _drop_field(self, name):
		frappe.delete_doc("Custom Field", name, force=True)
		frappe.db.commit()

	def _maps(self):
		return frappe.get_all(
			"Flowlane Process Map", filters={"intel_cycle": CYCLE, "intel_company": COMPANY}, pluck="name"
		)

	def _step_ids(self):
		return {
			r.name: r.step_id
			for r in frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, fields=["name", "step_id"])
		}

	def _edges(self):
		ids = self._step_ids()
		edges = {}
		for name, step_id in ids.items():
			for row in frappe.get_doc("Flowlane Map Step", name).connections:
				edges[(step_id, ids[row.to_step])] = row
		return edges

	def test_generate_creates_hierarchy_and_map(self):
		doc = frappe.get_doc("Flowlane Process Map", self.map)
		self.assertEqual(
			(doc.intel_role, doc.intel_cycle, doc.intel_company, doc.map_type, doc.direction),
			("To-Be Design", CYCLE, COMPANY, "To-Be", "Left-to-Right"),
		)
		self.assertEqual(json.loads(doc.intel_variants), ["Standard"])
		sub = frappe.get_doc("Flowlane Sub Process", doc.sub_process)
		self.assertEqual(sub.title, "To-Be Design")
		process = frappe.get_doc("Flowlane Process", sub.parent_process)
		self.assertEqual(process.process_name, "Procure to Pay")
		self.assertTrue(frappe.db.exists("Flowlane Client", process.client))

	def test_default_variant_steps(self):
		ids = set(self._step_ids().values())
		self.assertTrue({"Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"} <= ids)
		edges = self._edges()
		for pair in [
			("Material Request", "Purchase Order"),
			("Purchase Order", "Purchase Receipt"),
			("Purchase Receipt", "Purchase Invoice"),
			("Purchase Invoice", "Payment Entry"),
		]:
			self.assertEqual(edges[pair].intel_state, "Standard")
			self.assertTrue(edges[pair].intel_transition)
			self.assertTrue(frappe.db.exists("Intel Variant", edges[pair].intel_variant))

	def test_configured_only_for_user_customizations(self):
		states = {
			r.step_id: r.intel_state
			for r in frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, fields=["step_id", "intel_state"])
		}
		self.assertEqual(states["Purchase Receipt"], "Standard")
		self.assertFalse(_is_configured("Purchase Order"))
		field = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Purchase Order",
				"fieldname": "intel_test_field",
				"fieldtype": "Data",
				"label": "Intel Test",
				"is_system_generated": 0,
			}
		).insert()
		self._committed = True  # Custom Field DDL commits the setUp data; _cleanup removes it
		self.addCleanup(self._drop_field, field.name)
		self.assertTrue(_is_configured("Purchase Order"))

	def test_deviation_variant_marked(self):
		apply_variants(self.map, ["Skip receipt"])
		row = self._edges()[("Purchase Order", "Purchase Invoice")]
		self.assertEqual(row.intel_state, "Deviation")
		self.assertEqual(row.label, "Skip receipt")

	def test_default_variant_applied_first(self):
		apply_variants(self.map, ["Make-to-order via MR", "Standard"])
		edges = self._edges()
		self.assertEqual(edges[("Material Request", "Purchase Order")].intel_state, "Standard")
		self.assertEqual(edges[("Sales Order", "Material Request")].intel_state, "Deviation")

	def test_generate_is_idempotent_per_scope(self):
		self.assertEqual(generate_tobe(CYCLE, COMPANY, ["Skip receipt"]), self.map)
		self.assertEqual(apply_variants(self.map, ["Standard"]), {"added_steps": 0, "added_connections": 0})

	def test_rules_and_roles_suggested(self):
		rows = frappe.get_all(
			"Intel Role Matrix Row",
			filters={"process_map": self.map, "action": "Submit", "doctype_name": "Purchase Order", "lane": "Purchase"},
		)
		self.assertTrue(rows)
		gate_rules = frappe.get_all("Intel Rule", filters={"process_map": self.map, "source": "Setting"}, pluck="plain_text")
		self.assertTrue(any(frappe.db.get_value("Intel Setting Gate", {"plain_label": t.split(" (currently")[0]}, "fieldname") == "pr_required" for t in gate_rules))

	def test_regenerate_after_archive_gets_new_map(self):
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_archived", 1)
		new = generate_tobe(CYCLE, COMPANY)
		self.assertNotEqual(new, self.map)
		self.assertEqual(frappe.db.get_value("Flowlane Process Map", new, "version_label"), f"{COMPANY} (2)")
