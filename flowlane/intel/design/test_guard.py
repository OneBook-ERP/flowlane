import frappe
from frappe.tests import IntegrationTestCase

from flowlane.api.map import get_map, save_steps, set_thumbnail
from flowlane.intel.design.guard import intel_write
from flowlane.intel.design.testing import ensure_test_company


class TestClassicEditorGuard(IntegrationTestCase):
	def _insert(self, values):
		doc = frappe.get_doc(values).insert()
		self.addCleanup(self._delete, doc.doctype, doc.name)
		return doc

	def _delete(self, doctype, name):
		with intel_write():
			frappe.delete_doc(doctype, name, force=True)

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
		with intel_write():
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

	def _intel_step(self):
		m = self._map(intel_role="To-Be Design")
		with intel_write():
			step = self._insert(
				{
					"doctype": "Flowlane Map Step",
					"process_map": m.name,
					"step_id": "S1",
					"step_name": "One",
					"lane_role": "Sales Manager",
					"node_type": "Process/Task",
				}
			)
		return m, step

	def test_get_map_reads_intel_map(self):
		m = self._map(intel_role="To-Be Design")
		self.assertEqual(get_map(m.name)["map"]["name"], m.name)

	def test_set_thumbnail_rejects_intel_map(self):
		m = self._map(intel_role="To-Be Design")
		with self.assertRaises(frappe.ValidationError):
			set_thumbnail(m.name, "data:image/png;base64,AAAA")

	def test_direct_step_save_blocked_unless_intel_write(self):
		_m, step = self._intel_step()
		step.step_name = "Changed"
		with self.assertRaises(frappe.ValidationError):
			step.save()
		step = frappe.get_doc("Flowlane Map Step", step.name)
		step.step_name = "Changed"
		with intel_write():
			step.save()
		self.assertEqual(frappe.db.get_value("Flowlane Map Step", step.name, "step_name"), "Changed")

	def test_intel_map_fields_locked_outside_intel_write(self):
		m = self._map(intel_role="To-Be Design", intel_cycle="P2P", intel_company=ensure_test_company())
		for field, value in (
			("intel_role", None),
			("intel_company", ensure_test_company("_Test Intel Co 2", "TIC2")),
			("intel_cycle", "O2C"),
			("intel_variants", "[]"),
			("intel_suppressed", "[]"),
			("intel_archived", 1),
		):
			doc = frappe.get_doc("Flowlane Process Map", m.name)
			doc.set(field, value)
			with self.assertRaises(frappe.ValidationError, msg=field):
				doc.save()
		doc = frappe.get_doc("Flowlane Process Map", m.name)
		doc.map_title = "Renamed"
		doc.save()  # non-Intel fields stay editable
		doc.intel_variants = "[]"
		with intel_write():
			doc.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.client.set_value("Flowlane Process Map", m.name, "intel_role", "")

	def test_classic_map_cannot_become_intel(self):
		m = self._map()
		m.intel_role = "To-Be Design"
		with self.assertRaises(frappe.ValidationError):
			m.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Flowlane Process Map", "sub_process": m.sub_process, "map_type": "As-Is", "intel_role": "To-Be Design"}
			).insert()
