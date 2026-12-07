import frappe

from flowlane.intel.design.guard import intel_write
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff.snapshot import CONNECTION, _sorted, build_snapshot, canonical, content_hash, lane_hashes, lane_slices, rebuild_args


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
			# a rule on the step (stage A content): gaps left the A snapshot for the register in schema 3 (R71)
			frappe.get_doc(
				{"doctype": "Intel Rule", "process_map": self.map, "map_step": step_name, "rule_type": "Other", "plain_text": "Touch", "source": "Consultant"}
			).insert(ignore_permissions=True)
		before, after = lane_hashes(snap), lane_hashes(build_snapshot(self.map))
		self.assertNotEqual(before[lanes[0]], after[lanes[0]])
		for lane in lanes[1:]:
			self.assertEqual(before[lane], after[lane])

	def test_gates_use_natural_keys(self):
		gates = build_snapshot(self.map)["gates"]
		names = set(frappe.get_all("Intel Setting Gate", pluck="name"))
		for g in gates:
			self.assertIn(".", g["gate"])
			self.assertNotIn(g["gate"], names)

	def test_dangling_connection_skipped(self):
		parent = frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, pluck="name")[0]
		before = len(build_snapshot(self.map)["connections"])
		frappe.get_doc(  # bypass controller validation to simulate a stale row
			{"doctype": CONNECTION, "parent": parent, "parenttype": "Flowlane Map Step", "parentfield": "connections", "to_step": "gone-step", "idx": 99}
		).db_insert()
		after = build_snapshot(self.map)["connections"]
		self.assertEqual(len(after), before)
		self.assertNotIn("gone-step", canonical(after))

	def test_map_level_rule_changes_overall_only(self):
		before = lane_hashes(build_snapshot(self.map))
		self.assertIn("Overall", before)
		rule = frappe.get_all("Intel Rule", filters={"process_map": self.map, "map_step": ["is", "not set"]}, pluck="name")[0]
		with intel_write():
			frappe.db.set_value("Intel Rule", rule, "plain_text", "changed text")
		after = lane_hashes(build_snapshot(self.map))
		self.assertNotEqual(before["Overall"], after["Overall"])
		for lane in before.keys() - {"Overall"}:
			self.assertEqual(before[lane], after[lane])


class TestSnapshotWithoutSubtypes(IntelDesignTestCase):
	def test_p2p_snapshot_hash_unchanged(self):
		"""Designs without sub-types hash as before E1: no `subtype` key, step ids are DocTypes, and every signed P2P/O2C
		pack whose map was not edited since signing rebuilds to its stored content hash."""
		import json

		snap = build_snapshot(self.make_design())
		self.assertTrue(all("subtype" not in s for s in snap["steps"]))
		self.assertTrue(all(s["step_id"] == s["doctype"] for s in snap["steps"] if s["doctype"]))
		legacy_keys = {"step_id", "name", "doctype", "lane", "intel_state"}
		packs = frappe.get_all(
			"Intel Signed Pack",
			filters={"status": "Signed", "cycle": ["in", ["P2P", "O2C"]], "stage": ["in", ["Full", "A"]]},  # B packs carry no steps
			fields=["name", "process_map", "snapshot", "content_hash"],
		)
		if not packs:
			self.skipTest("no signed P2P/O2C packs on this site")
		matched = 0
		for pack in packs:
			stored = json.loads(pack.snapshot)
			rebuilt = build_snapshot(pack.process_map, **rebuild_args(stored))  # schema and JS acknowledgement as signed
			keys = legacy_keys | ({"step_code"} if stored.get("schema", 1) >= 3 else set())  # staged A carries step codes (R71)
			self.assertEqual({k for s in rebuilt["steps"] for k in s}, keys, pack.name)
			if rebuilt["steps"] == stored["steps"] and rebuilt["connections"] == stored["connections"]:
				matched += content_hash(rebuilt) == pack.content_hash
		self.assertGreater(matched, 0, "no signed P2P/O2C pack rebuilds to its stored hash")

	def test_o2c_signed_pack_rebuilds_to_its_hash(self):
		"""Demo site only: O2C pack 373huqs6nu (map unedited since signing) rebuilds to its stored content hash."""
		pack = frappe.db.get_value("Intel Signed Pack", "373huqs6nu", ["process_map", "content_hash"], as_dict=True)
		if frappe.local.site != "intel.localhost" or not pack:
			self.skipTest("needs the intel.localhost demo packs")
		self.assertEqual(content_hash(build_snapshot(pack.process_map, schema=1)), pack.content_hash)  # signed before step cards
