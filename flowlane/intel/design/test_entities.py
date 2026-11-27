import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.design.guard import intel_write


class TestDesignEntities(IntegrationTestCase):
	def setUp(self):
		self.map = self._make_map()

	def _insert(self, values):
		doc = frappe.get_doc(values).insert()
		self.addCleanup(self._delete, doc.doctype, doc.name)
		return doc

	def _delete(self, doctype, name):
		with intel_write():
			frappe.delete_doc(doctype, name, force=True, ignore_missing=True)

	def _make_map(self):
		client = self._insert({"doctype": "Flowlane Client", "client_name": frappe.generate_hash(length=10)})
		process = self._insert({"doctype": "Flowlane Process", "client": client.name, "process_name": "P"})
		sub = self._insert({"doctype": "Flowlane Sub Process", "parent_process": process.name, "title": "S"})
		with intel_write():
			return self._insert(
				{"doctype": "Flowlane Process Map", "sub_process": sub.name, "map_type": "To-Be", "intel_role": "To-Be Design"}
			).name

	def _gap(self, **extra):
		values = {
			"doctype": "Intel Gap",
			"process_map": self.map,
			"gap_type": "Workflow",
			"title": "G",
			"acceptance_test": "Approver can approve",
		}
		values.update(extra)
		return frappe.get_doc(values)

	def test_gap_requires_acceptance_test(self):
		self.assertRaises(frappe.ValidationError, self._gap(acceptance_test="").insert)

	def test_verified_stamps_user(self):
		gap = self._insert(self._gap().as_dict())
		self.assertEqual(gap.status, "Open")
		self.assertFalse(gap.verified_by)
		gap.status = "Verified"
		gap.save()
		self.assertEqual(gap.verified_by, frappe.session.user)
		self.assertTrue(gap.verified_on)

	def test_role_row_unique(self):
		row = {
			"doctype": "Intel Role Matrix Row",
			"process_map": self.map,
			"lane": "Sales",
			"doctype_name": "Sales Order",
			"action": "Approve",
		}
		self._insert(dict(row))
		self.assertRaises(frappe.DuplicateEntryError, frappe.get_doc(dict(row)).insert)
		self._insert({**row, "action": "Submit"})

	def test_rule_and_scope_insert(self):
		self._insert({"doctype": "Intel Rule", "process_map": self.map, "plain_text": "x", "machine_checkable": 1})
		self._insert({"doctype": "Intel Scope Item", "process_map": self.map, "kind": "Assumption", "text": "y"})

	def _step(self, map_name):
		with intel_write():
			return self._insert(
				{"doctype": "Flowlane Map Step", "process_map": map_name, "step_id": "S1", "step_name": "One", "lane_role": "Sales Manager", "node_type": "Process/Task"}
			).name

	def test_entities_need_active_intel_map(self):
		classic = frappe.get_doc({"doctype": "Flowlane Process Map", "sub_process": frappe.db.get_value("Flowlane Process Map", self.map, "sub_process"), "map_type": "As-Is"}).insert()
		self.addCleanup(self._delete, "Flowlane Process Map", classic.name)
		rows = (
			{"doctype": "Intel Gap", "gap_type": "Other", "title": "G", "acceptance_test": "ok"},
			{"doctype": "Intel Rule", "plain_text": "x"},
			{"doctype": "Intel Role Matrix Row", "lane": "L", "doctype_name": "Sales Order", "action": "Create"},
			{"doctype": "Intel Scope Item", "kind": "Assumption", "text": "y"},
		)
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_archived", 1)
		for row in rows:
			with self.assertRaises(frappe.ValidationError, msg=row["doctype"]):
				frappe.get_doc({**row, "process_map": classic.name}).insert()
			with self.assertRaises(frappe.ValidationError, msg=row["doctype"]):
				frappe.get_doc({**row, "process_map": self.map}).insert()

	def test_entity_step_must_belong_to_map(self):
		other = self._make_map()
		foreign = self._step(other)
		with self.assertRaises(frappe.ValidationError):
			self._gap(map_step=foreign).insert()
		own = self._step(self.map)
		self.assertTrue(self._insert(self._gap(map_step=own).as_dict()))
