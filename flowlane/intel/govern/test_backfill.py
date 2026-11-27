import json

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, get_datetime, now_datetime

from flowlane.intel.demo.chains import build_p2p_chain
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company
from flowlane.intel.govern.backfill import run_backfill


class TestBackfill(IntegrationTestCase):
	def setUp(self):
		ensure_test_company()
		self.since = add_to_date(now_datetime(), minutes=-1)
		self.addCleanup(frappe.db.rollback)

	def _events(self, doctype, name):
		rows = frappe.get_all(
			"Intel Event", filters={"ref_doctype": doctype, "ref_name": name}, fields=["event", "ts", "ts_quality", "company", "user"]
		)
		return {r.event: r for r in rows}

	def test_backfill_created_exact_submitted_approx(self):
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01", stages=("mr", "po"))
		po = frappe.db.get_value("Purchase Order", chain["po"], ["creation", "modified"], as_dict=True)
		stats = run_backfill(self.since)
		self.assertGreaterEqual(stats["created"], 2)
		ev = self._events("Purchase Order", chain["po"])
		self.assertEqual(ev["Created"].ts_quality, "Exact")
		self.assertEqual(get_datetime(ev["Created"].ts), po.creation)
		self.assertEqual(ev["Submitted"].ts_quality, "Approx")
		self.assertEqual(get_datetime(ev["Submitted"].ts), po.modified)
		self.assertEqual(ev["Created"].company, TEST_COMPANY)

	def test_version_gives_exact_submit_and_cancel(self):
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01", stages=("mr",))
		mr = chain["mr"]
		ts = "2026-11-02 10:00:00"
		for old, new in ((0, 1), (1, 2)):
			version = frappe.get_doc(
				{
					"doctype": "Version",
					"ref_doctype": "Material Request",
					"docname": mr,
					"data": json.dumps({"changed": [["docstatus", old, new]], "added": [], "removed": [], "row_changed": []}),
				}
			).insert(ignore_permissions=True)
			frappe.db.set_value("Version", version.name, "creation", ts if new == 1 else "2026-11-03 11:00:00")
		frappe.db.set_value("Material Request", mr, "docstatus", 2, update_modified=False)
		run_backfill(self.since)
		ev = self._events("Material Request", mr)
		self.assertEqual((ev["Submitted"].ts_quality, str(get_datetime(ev["Submitted"].ts))), ("Exact", ts))
		self.assertEqual((ev["Cancelled"].ts_quality, str(get_datetime(ev["Cancelled"].ts))), ("Exact", "2026-11-03 11:00:00"))

	def test_backfill_idempotent_and_respects_capture(self):
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01", stages=("mr",))
		frappe.get_doc(
			{
				"doctype": "Intel Event", "ref_doctype": "Material Request", "ref_name": chain["mr"], "event": "Created",
				"ts": now_datetime(), "ts_quality": "Exact", "source": "System",
			}
		).insert(ignore_permissions=True)  # as if live capture got there first
		run_backfill(self.since)
		count = frappe.db.count("Intel Event", {"ref_name": chain["mr"]})
		self.assertEqual(count, 2)  # captured Created kept, Submitted added
		again = run_backfill(self.since)
		self.assertEqual(sum(again[k] for k in ("created", "submitted", "cancelled", "amended")), 0)
		self.assertEqual(frappe.db.count("Intel Event", {"ref_name": chain["mr"]}), 2)
