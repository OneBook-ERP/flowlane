import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.design.clone import clone_design
from flowlane.intel.design.generate import generate_tobe
from flowlane.intel.design.guard import intel_write

CYCLE = "P2P"
COMPANY = "Demo Trading Co"
OTHER = "Demo Retail Co"


class TestClone(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(self._cleanup)
		if not frappe.db.exists("Company", OTHER):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": OTHER,
					"abbr": "DRC",
					"default_currency": "INR",
					"country": "India",
				}
			).insert()
		self.map = generate_tobe(CYCLE, COMPANY)
		step = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Order"})
		for status in ("Open", "Verified"):
			frappe.get_doc(
				{
					"doctype": "Intel Gap",
					"process_map": self.map,
					"map_step": step,
					"gap_type": "Other",
					"title": f"G {status}",
					"acceptance_test": "works",
					"status": status,
					"owner_user": "Administrator",
					"verified_by": "Administrator" if status == "Verified" else None,
					"verified_on": "2026-01-01 10:00:00" if status == "Verified" else None,
					"evidence": "e" if status == "Verified" else None,
				}
			).insert()
		frappe.get_doc({"doctype": "Intel Scope Item", "process_map": self.map, "kind": "Assumption", "text": "A"}).insert()

	def _cleanup(self):
		frappe.db.rollback()
		maps = frappe.get_all("Flowlane Process Map", filters={"intel_cycle": CYCLE, "intel_company": ["in", [COMPANY, OTHER]]}, pluck="name")
		with intel_write():
			for doctype in ("Intel Gap", "Intel Scope Item", "Intel Rule", "Intel Role Matrix Row", "Flowlane Map Step"):
				for name in frappe.get_all(doctype, filters={"process_map": ["in", maps]}, pluck="name"):
					frappe.delete_doc(doctype, name, force=True, ignore_missing=True)
			for name in maps:
				frappe.delete_doc("Flowlane Process Map", name, force=True, ignore_missing=True)

	def _count(self, doctype, map):
		return frappe.db.count(doctype, {"process_map": map})

	def test_clone_to_second_company(self):
		before = frappe.get_doc("Flowlane Process Map", self.map).as_dict()
		new = clone_design(self.map, OTHER)
		self.assertNotEqual(new, self.map)
		doc = frappe.get_doc("Flowlane Process Map", new)
		self.assertEqual((doc.intel_company, doc.intel_cycle, doc.intel_role), (OTHER, CYCLE, "To-Be Design"))
		for doctype in ("Flowlane Map Step", "Intel Gap", "Intel Rule", "Intel Role Matrix Row", "Intel Scope Item"):
			self.assertEqual(self._count(doctype, new), self._count(doctype, self.map), doctype)
		self.assertEqual(set(frappe.get_all("Intel Gap", filters={"process_map": new}, pluck="status")), {"Open"})
		self.assertEqual(set(frappe.get_all("Intel Gap", filters={"process_map": self.map}, pluck="status")), {"Open", "Verified"})
		for gap in frappe.get_all("Intel Gap", filters={"process_map": new}, fields=["owner_user", "verified_by", "verified_on", "evidence"]):
			self.assertEqual(tuple(gap.values()), (None, None, None, None))
		old_steps = set(frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, pluck="name"))
		for step in frappe.get_all("Flowlane Map Step", filters={"process_map": new}, pluck="name"):
			for row in frappe.get_doc("Flowlane Map Step", step).connections:
				self.assertNotIn(row.to_step, old_steps)
				self.assertEqual(frappe.db.get_value("Flowlane Map Step", row.to_step, "process_map"), new)
		self.assertEqual(
			sum(len(frappe.get_doc("Flowlane Map Step", s).connections) for s in old_steps),
			sum(len(frappe.get_doc("Flowlane Map Step", s).connections) for s in frappe.get_all("Flowlane Map Step", filters={"process_map": new}, pluck="name")),
		)
		self.assertEqual(frappe.get_doc("Flowlane Process Map", self.map).intel_company, before.intel_company)

	def test_clone_refuses_existing_scope(self):
		clone_design(self.map, OTHER)
		with self.assertRaises(frappe.ValidationError):
			clone_design(self.map, OTHER)
		with self.assertRaises(frappe.ValidationError):
			clone_design(self.map, COMPANY)

	def test_clone_refuses_archived_source(self):
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_archived", 1)
		with self.assertRaises(frappe.ValidationError):
			clone_design(self.map, OTHER)

	def test_clone_refuses_non_tobe_source(self):
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_role", "")
		with self.assertRaises(frappe.ValidationError):
			clone_design(self.map, OTHER)
