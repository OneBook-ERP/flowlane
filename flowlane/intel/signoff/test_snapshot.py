import frappe

from flowlane.intel.design.guard import intel_write
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff.snapshot import _sorted, build_snapshot, canonical, content_hash, lane_hashes, lane_slices


class TestSnapshot(IntelDesignTestCase):
	def setUp(self):
		self.map = self.make_design()

	def test_hash_stable_across_runs(self):
		a, b = build_snapshot(self.map), build_snapshot(self.map)
		self.assertEqual(canonical(a), canonical(b))
		self.assertEqual(content_hash(a), content_hash(b))
		self.assertEqual(len(content_hash(a)), 64)
		self.assertTrue(a["steps"])
		self.assertTrue(all("kind" in c for c in a["connections"]))

	def test_hash_ignores_row_order(self):
		snap = build_snapshot(self.map)
		shuffled = {k: list(reversed(v)) if isinstance(v, list) else v for k, v in snap.items()}
		self.assertEqual(content_hash(_sorted(shuffled)), content_hash(snap))

	def test_lane_hash_changes_only_for_touched_lane(self):
		snap = build_snapshot(self.map)
		lanes = list(lane_slices(snap))
		self.assertGreater(len(lanes), 1)
		step = next(s for s in snap["steps"] if s["lane"] == lanes[0])
		step_name = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": step["step_id"]})
		with intel_write():
			frappe.get_doc(
				{
					"doctype": "Intel Gap",
					"process_map": self.map,
					"map_step": step_name,
					"gap_type": frappe.get_meta("Intel Gap").get_field("gap_type").options.split("\n")[0],
					"title": "Touch",
					"acceptance_test": "x",
				}
			).insert(ignore_permissions=True)
		before, after = lane_hashes(snap), lane_hashes(build_snapshot(self.map))
		self.assertNotEqual(before[lanes[0]], after[lanes[0]])
		for lane in lanes[1:]:
			self.assertEqual(before[lane], after[lane])
