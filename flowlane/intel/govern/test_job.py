import json

import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.design.testing import TEST_COMPANY
from flowlane.intel.govern import job
from flowlane.intel.govern.test_cases import PO, CaseTestCase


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
