import frappe
from frappe.tests import IntegrationTestCase

from flowlane.api.map import save_steps


class TestClassicEditorGuard(IntegrationTestCase):
	def _insert(self, values):
		doc = frappe.get_doc(values).insert()
		self.addCleanup(lambda: frappe.delete_doc(doc.doctype, doc.name, force=True))
		return doc

	def _map(self, **extra):
		client = self._insert(
			{"doctype": "Flowlane Client", "client_name": frappe.generate_hash(length=10)}
		)
		process = self._insert(
			{"doctype": "Flowlane Process", "client": client.name, "process_name": "P"}
		)
		sub = self._insert(
			{"doctype": "Flowlane Sub Process", "parent_process": process.name, "title": "S"}
		)
		return self._insert(
			{"doctype": "Flowlane Process Map", "sub_process": sub.name, "map_type": "To-Be", **extra}
		)

	def test_save_steps_rejects_intel_map(self):
		m = self._map(intel_role="To-Be Design")
		with self.assertRaises(frappe.ValidationError) as ctx:
			save_steps(m.name, [])
		self.assertIn("managed by Process Intel", str(ctx.exception))
		self.assertIn(f"/flowlane/intel/design/{m.name}", str(ctx.exception))

	def test_save_steps_still_works_for_classic_map(self):
		m = self._map()
		steps = [
			{"uid": "a", "step_id": "S1", "step_name": "One", "lane_role": "Sales Manager", "node_type": "Process/Task", "connections": [{"to_uid": "b"}]},
			{"uid": "b", "step_id": "S2", "step_name": "Two", "lane_role": "Sales Manager", "node_type": "Process/Task", "connections": []},
		]
		result = save_steps(m.name, steps)
		self.assertEqual(set(result["uid_map"]), {"a", "b"})
		self.assertEqual(frappe.db.count("Flowlane Map Step", {"process_map": m.name}), 2)
