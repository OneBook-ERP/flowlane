import json

import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.demo import chains
from flowlane.intel.design.testing import TEST_COMPANY
from flowlane.intel.govern import cases, checks, job
from flowlane.intel.govern.test_cases import PE, PI, PO, CaseTestCase


class TestJob(CaseTestCase):
	def test_job_runs_end_to_end_small(self):
		chain = self.chain(stages=("mr", "po", "pr", "pi", "pe"))
		self.make_pack()
		summary = job.run_mining(full=True)
		self.assertTrue(summary["full"])
		self.assertIn("duration_seconds", summary)
		self.assertTrue(frappe.db.exists("Intel Case", {"anchor_name": chain["po"]}))
		self.assertTrue(frappe.db.exists("Intel Event", {"ref_name": chain["po"], "event": "Submitted"}))
		self.assertTrue(frappe.db.exists("Intel Edge Stat", {"company": TEST_COMPANY, "to_doctype": PO}))
		settings = frappe.get_single("Intel Settings")
		self.assertTrue(settings.last_mined_at)
		self.assertEqual(json.loads(settings.last_mining_summary)["full"], True)

	def test_second_run_is_incremental_and_idempotent(self):
		self.chain(stages=("mr", "po"))
		job.run_mining(full=True)
		cases = frappe.db.count("Intel Case", {"company": TEST_COMPANY})
		summary = job.run_mining()
		self.assertFalse(summary["full"])
		self.assertTrue(summary["since"])
		self.assertEqual(frappe.db.count("Intel Case", {"company": TEST_COMPANY}), cases)

	def test_incremental_run_folds_a_downstream_only_change_into_its_case(self):
		chain = self.chain(stages=("mr", "po", "pr", "pi"))
		self.make_pack()
		job.run_mining(full=True)
		case = self.case_of(chain)
		self.assertNotIn("Payment Entry", case.path_signature)
		modified = case.modified
		pe = chains.make_payment(PI, chain["pi"], now_datetime())
		self.event(PE, pe, "Created", "intel-case-test@example.com", "Stock")  # Stock may not create payments
		summary = job.run_mining()["cycles"]["P2P"]
		self.assertEqual(summary["cases"]["cases"], 1)  # only the case of the changed chain
		self.assertEqual(summary["checks"]["cases"], 1)
		case = self.case_of(chain)
		self.assertIn("Purchase Invoice > Payment Entry", case.path_signature)
		self.assertTrue([e for e in self.exceptions("Role") if e.ref_name == pe])
		self.assertGreater(case.modified, modified)
		again = job.run_mining()["cycles"]["P2P"]
		self.assertEqual(again["checks"]["cases"], 1 if again["cases"]["cases"] else 0)  # a check never counts as a rebuild

	def test_check_verdicts_do_not_touch_modified(self):
		chain = self.chain(stages=("mr", "po"))
		self.make_pack()
		cases.build_cases("P2P", company=TEST_COMPANY)
		before = self.case_of(chain).modified
		checks.run_checks("P2P", company=TEST_COMPANY)
		self.assertEqual(self.case_of(chain).modified, before)

	def test_scheduled_mine_respects_schedule(self):
		calls = []
		self.addCleanup(frappe.db.rollback)
		original = job.enqueue_mining
		job.enqueue_mining = lambda *a, **k: calls.append(1)
		self.addCleanup(setattr, job, "enqueue_mining", original)
		for schedule, trigger, expected in (
			("Manual", "daily", 0),
			("Manual", "hourly", 0),
			("Nightly", "hourly", 0),
			("Nightly", "daily", 1),
			("Hourly", "daily", 0),
			("Hourly", "hourly", 1),
		):
			calls.clear()
			frappe.db.set_single_value("Intel Settings", "mining_schedule", schedule)
			job.scheduled_mine(trigger)
			self.assertEqual(len(calls), expected, (schedule, trigger))

	def test_scheduler_hooks_registered(self):
		events = frappe.get_hooks("scheduler_events")
		self.assertIn("flowlane.intel.govern.job.scheduled_mine_daily", events["daily"])
		self.assertIn("flowlane.intel.govern.job.scheduled_mine_hourly", events["hourly"])
