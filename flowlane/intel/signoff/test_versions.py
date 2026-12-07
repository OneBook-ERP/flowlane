import json

import frappe

from flowlane.intel.design.guard import intel_write
from flowlane.intel.signoff import pack as pk
from flowlane.intel.signoff.snapshot import OVERALL, build_snapshot, lane_hashes
from flowlane.intel.signoff.test_pack import PackTestCase


class TestVersions(PackTestCase):
	def add_gap(self, lane: str, title: str = "Touch") -> None:
		snap = build_snapshot(self.map)
		step_id = next(s["step_id"] for s in snap["steps"] if s["lane"] == lane)
		step = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": step_id})
		with intel_write():  # a rule on the lane's step: stage A content since gaps moved to the register (R71)
			frappe.get_doc(
				{"doctype": "Intel Rule", "process_map": self.map, "map_step": step, "rule_type": "Other", "plain_text": title, "source": "Consultant"}
			).insert(ignore_permissions=True)

	def lanes(self) -> list[str]:
		return [lane for lane in lane_hashes(build_snapshot(self.map)) if lane != OVERALL]

	def signed_v1(self) -> str:
		first = self.submit()
		self.approve_all(first)
		return first

	def test_carry_forward_unchanged_lanes(self):
		first = self.signed_v1()
		lanes = self.lanes()
		self.assertGreater(len(lanes), 2)
		self.add_gap(lanes[0])
		second = frappe.get_doc(pk.PACK, self.submit())
		self.assertEqual(second.version, "1.1")
		self.assertEqual(second.previous_pack, first)
		rows = {r.scope: r for r in second.signatories}
		self.assertEqual(rows[lanes[0]].status, "Pending")
		self.assertEqual(rows[OVERALL].status, "Pending")
		prev = {r.scope: r for r in frappe.get_doc(pk.PACK, first).signatories}
		for lane in lanes[1:]:
			self.assertEqual((rows[lane].status, rows[lane].carried_from), ("Carried", first))
			self.assertEqual(rows[lane].approved_hash, prev[lane].approved_hash)
		self.assertEqual(json.loads(second.change_summary)["changed_lanes"], [lanes[0]])
		self.approve_all(second.name)
		self.assertEqual(frappe.db.get_value(pk.PACK, second.name, "status"), "Signed")

	def test_overall_always_resigns(self):
		self.signed_v1()
		second = frappe.get_doc(pk.PACK, self.submit())  # nothing changed
		rows = {r.scope: r.status for r in second.signatories}
		self.assertEqual(rows.pop(OVERALL), "Pending")
		self.assertTrue(rows and all(s == "Carried" for s in rows.values()))
		self.assertEqual(second.version, "1.1")

	def test_major_bump_when_most_lanes_change(self):
		self.signed_v1()
		lanes = self.lanes()
		for lane in lanes[: len(lanes) // 2 + 1]:
			self.add_gap(lane)
		second = frappe.get_doc(pk.PACK, self.submit())
		self.assertEqual(second.version, "2.0")
		self.approve_all(second.name)
		self.add_gap(lanes[-1], "Another")
		self.assertEqual(frappe.get_doc(pk.PACK, self.submit()).version, "2.1")

	def test_minor_one_nine_to_one_ten(self):
		first = self.signed_v1()
		frappe.db.set_value(pk.PACK, first, "version", "1.9")
		self.assertEqual(frappe.get_doc(pk.PACK, self.submit()).version, "1.10")
