import frappe

from flowlane.intel.acceptance import artefacts, trace
from flowlane.intel.acceptance.test_uat import OWNER, TESTER, UatTestCase
from flowlane.intel.api import register as api
from flowlane.intel.signoff import pack as pk


class TestTrace(UatTestCase):
	def test_trace_chain_complete(self):
		d, run = self.started()
		for t in ("TIC-P2P-T001a", "TIC-P2P-T001b"):
			self.as_user(TESTER, api.record_result, run["name"], t, "Pass")
		self.as_user(OWNER, api.sign_run, run["name"])
		rows = api.get_trace(self.map)["rows"]
		gap_row = next(r for r in rows if r["test_ids"] == ["TIC-P2P-T001a"])
		a_version = frappe.db.get_value(pk.PACK, run["a_pack"], "version")
		b_version = frappe.db.get_value(pk.PACK, d["b"], "version")
		self.assertEqual(
			{k: gap_row[k] for k in ("step_code", "step_name", "req_id", "moscow", "gap_id", "fix_type", "tier", "approval_status", "artefacts")},
			{"step_code": "P2P.04.01", "step_name": "Purchase Order", "req_id": d["req"]["req_id"], "moscow": "Must", "gap_id": d["el"]["gap_id"], "fix_type": "C3", "tier": "T1", "approval_status": "Approved", "artefacts": ["Other: Budget code spec"]},
		)
		self.assertEqual((gap_row["latest_result"]["result"], gap_row["latest_result"]["run_id"]), ("Pass", run["run_id"]))
		self.assertEqual(gap_row["signed"], {"a_version": a_version, "b_version": b_version, "uat_run": run["run_id"]})
		req_row = next(r for r in rows if r["test_ids"] == ["TIC-P2P-T001b"])
		self.assertEqual((req_row["req_id"], req_row["gap_id"]), (d["req"]["req_id"], None))
		csv = trace.to_csv(rows)
		self.assertTrue(csv.startswith(",".join(trace.COLUMNS)))
		self.assertIn("TIC-P2P-T001a", csv)

	def test_trace_lists_uncovered_steps(self):
		rows = trace.trace_rows(self.map)
		steps = frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, pluck="intel_step_code")
		self.assertEqual(sorted(r["step_code"] for r in rows), sorted(steps))
		self.assertTrue(all(r["note"] == trace.NO_REQUIREMENT and r["req_id"] is None for r in rows))
		req, el = self.register()
		rows = trace.trace_rows(self.map)
		po = [r for r in rows if r["step_code"] == "P2P.04.01"]
		self.assertEqual([(r["req_id"], r["gap_id"], r["test_ids"], r["note"]) for r in po], [(req["req_id"], el["gap_id"], ["TIC-P2P-T001a"], None)])
		self.assertEqual(len([r for r in rows if r["note"] == trace.NO_REQUIREMENT]), len(steps) - 1)

	def test_csv_cells_never_run_as_formulas(self):
		self.assertEqual([trace._cell(v) for v in ("=HYPERLINK(\"x\")", "+1", "-2", "@SUM(A1)", "plain", None, 3)], ["'=HYPERLINK(\"x\")", "'+1", "'-2", "'@SUM(A1)", "plain", "", "3"])
		row = {"step_code": "P2P.04.01", "step_name": "=cmd|' /C calc'!A0", "artefacts": [], "test_ids": [], "note": None}
		self.assertIn("'=cmd", trace.to_csv([row]))
