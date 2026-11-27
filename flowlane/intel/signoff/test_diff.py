import copy

import frappe

from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff.diff import diff_snapshots
from flowlane.intel.signoff.snapshot import build_snapshot


class TestDiff(IntelDesignTestCase):
	def test_diff_detects_added_connection_and_changed_gap(self):
		snap = build_snapshot(self.make_design())
		old = copy.deepcopy(snap)
		step = snap["steps"][0]
		old["gaps"] = [{"step_id": step["step_id"], "gap_type": "Training", "title": "G", "acceptance_test": "a"}]
		new = copy.deepcopy(old)
		new["gaps"][0]["acceptance_test"] = "b"
		extra = {"from": step["step_id"], "to": "zz", "kind": "Link", "transition": "fp", "variant": None, "intel_state": "Standard", "label": None}
		new["connections"].append(extra)
		d = diff_snapshots(old, new)
		self.assertEqual(d["added"]["connections"], [extra])
		self.assertEqual(len(d["changed"]["gaps"]), 1)
		self.assertEqual(d["changed"]["gaps"][0]["new"]["acceptance_test"], "b")
		self.assertEqual(d["changed_lanes"], [step["lane"]])
		self.assertEqual(d["removed"]["steps"], [])

	def test_none_old_adds_everything(self):
		snap = build_snapshot(self.make_design())
		d = diff_snapshots(None, snap)
		self.assertEqual(len(d["added"]["steps"]), len(snap["steps"]))
		self.assertFalse(d["removed"]["steps"])
