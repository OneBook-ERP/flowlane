"""Scheduled mining: backfill (first run), links, cases, checks, stats for every cycle."""

import json
import time

import frappe
from frappe.utils import now_datetime

from flowlane.intel.govern.backfill import run_backfill
from flowlane.intel.govern.cases import Graph, build_cases
from flowlane.intel.govern.checks import run_checks
from flowlane.intel.govern.links import mine_links
from flowlane.intel.govern.stats import compute_stats

SETTINGS = "Intel Settings"
JOB_ID = "flowlane_intel_mining"


def scheduled_mine(trigger: str = "daily") -> None:
	"""Called by the hourly and daily scheduler events; Nightly runs on the daily tick, Hourly on the hourly tick."""
	schedule = frappe.db.get_single_value(SETTINGS, "mining_schedule") or "Nightly"
	if (schedule == "Hourly" and trigger == "hourly") or (schedule == "Nightly" and trigger == "daily"):
		enqueue_mining()


def scheduled_mine_hourly() -> None:
	scheduled_mine("hourly")


def scheduled_mine_daily() -> None:
	scheduled_mine("daily")


def enqueue_mining(full: bool = False):
	"""Queue a mining run; a run already queued or running under the same job_id is not duplicated."""
	return frappe.enqueue(
		"flowlane.intel.govern.job.run_mining", queue="long", timeout=3600, job_id=JOB_ID, deduplicate=True, full=full
	)


def run_mining(full: bool = False) -> dict:
	"""First run (nothing recorded in last_mined_at) or `full` backfills everything; later runs are incremental."""
	started = now_datetime()
	t0 = time.monotonic()
	last = None if full else frappe.db.get_single_value(SETTINGS, "last_mined_at")
	since = str(last) if last else None
	summary: dict = {"full": since is None, "since": since}
	summary["backfill"] = run_backfill(since)
	summary["links"] = mine_links(since)
	summary["cycles"] = {}
	for cycle in frappe.get_all("Intel Cycle", pluck="name"):
		graph = Graph(cycle)  # one link graph (and one read of status logs) per cycle and run
		if since is None:
			graph.preload_walks()
		built = build_cases(cycle, since, graph=graph)
		touched = built.pop("touched")
		summary["cycles"][cycle] = {
			"cases": built,
			"checks": run_checks(cycle, since, cases=touched if since else None, graph=graph),
			"stats": compute_stats(cycle, graph=graph),
		}
	summary["duration_seconds"] = round(time.monotonic() - t0, 2)
	frappe.db.set_single_value(SETTINGS, {"last_mined_at": started, "last_mining_summary": json.dumps(summary, default=str)})
	return summary  # the background worker (or bench execute) commits
