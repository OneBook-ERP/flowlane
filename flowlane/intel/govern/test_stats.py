import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.design.testing import TEST_COMPANY
from flowlane.intel.govern import cases
from flowlane.intel.govern.stats import compute_stats
from flowlane.intel.govern.test_cases import MR, PE, PI, PO, PR, CaseTestCase


class TestStats(CaseTestCase):
	def compute(self, **kw):
		cases.build_cases("P2P", company=TEST_COMPANY)  # node and edge membership comes from the cycle's cases
		return compute_stats("P2P", TEST_COMPANY, **kw)

	def edge(self, a, b):
		return frappe.get_all(
			"Intel Edge Stat",
			filters={"company": TEST_COMPANY, "from_doctype": a, "to_doctype": b},
			fields=["period", "count", "median_hours", "p90_hours", "pack"],
		)

	def node(self, doctype):
		return frappe.db.get_all("Intel Node Stat", filters={"company": TEST_COMPANY, "doctype": doctype}, fields=["count", "waiting", "rework_count", "period"])

	def timed_chain(self, hours: int, base):
		chain = self.chain(stages=("mr", "po"))
		self.event(MR, chain["mr"], "Created", ts=base)
		self.event(MR, chain["mr"], "Submitted", ts=base)
		self.event(PO, chain["po"], "Created", ts=add_to_date(base, hours=hours))
		return chain

	def test_median_delay(self):
		base = add_to_date(now_datetime(), days=-20)
		for hours in (10, 20, 60):
			self.timed_chain(hours, base)
		self.make_pack(effective=add_to_date(base, days=-30))
		self.compute()
		(row,) = self.edge(MR, PO)
		self.assertEqual(row.count, 3)
		self.assertEqual(row.median_hours, 20)
		self.assertEqual(row.p90_hours, 52)  # 20 + 0.8 * (60 - 20)
		self.assertEqual(row.period, add_to_date(base, hours=20).strftime("%Y-%m"))
		self.assertTrue(row.pack)

	def test_recompute_is_idempotent(self):
		self.timed_chain(10, add_to_date(now_datetime(), days=-20))
		self.compute()
		self.compute()
		self.assertEqual(len(self.edge(MR, PO)), 1)
		self.assertEqual(sum(n.count for n in self.node(PO)), 1)

	def test_exact_only_excludes_approx(self):
		chain = self.timed_chain(10, add_to_date(now_datetime(), days=-20))
		frappe.db.set_value("Intel Event", {"ref_name": chain["mr"]}, "ts_quality", "Approx")  # incl. any live-captured events
		self.compute()
		self.assertEqual(self.edge(MR, PO)[0].median_hours, 10)
		self.compute(exact_only=True)
		row = self.edge(MR, PO)[0]
		self.assertEqual(row.count, 1)  # still linked, but no exact timing: no duration (stored as 0)
		self.assertFalse(row.median_hours)

	def test_waiting_count(self):
		old = add_to_date(now_datetime(), days=-10)
		waiting = self.chain(stages=("po",))
		moved = self.chain(stages=("po", "pr"))
		fresh = self.chain(stages=("po",))
		for chain, ts in ((waiting, old), (moved, old), (fresh, now_datetime())):
			self.event(PO, chain["po"], "Created", ts=ts)
			self.event(PO, chain["po"], "Submitted", ts=ts)
		self.compute()
		self.assertEqual(sum(n.waiting for n in self.node(PO)), 1)  # `moved` has an outbound link, `fresh` is under 3 days
		self.assertEqual(sum(n.count for n in self.node(PO)), 3)

	def test_rework_count(self):
		chain = self.chain(stages=("po",))
		self.event(PO, chain["po"], "Created")
		self.event(PO, chain["po"], "Amended")
		self.compute()
		self.assertEqual(sum(n.rework_count for n in self.node(PO)), 1)

	def test_recompute_of_one_cycle_leaves_other_cycle_rows_alone(self):
		self.timed_chain(10, add_to_date(now_datetime(), days=-20))
		self.compute()
		frappe.get_doc({"doctype": "Intel Edge Stat", "cycle": "O2C", "company": TEST_COMPANY, "period": "2026-01", "from_doctype": "Sales Order", "to_doctype": "Sales Invoice", "count": 3}).insert(ignore_permissions=True)
		self.compute()
		self.assertTrue(frappe.db.exists("Intel Edge Stat", {"cycle": "O2C", "company": TEST_COMPANY}))
		self.assertEqual(frappe.db.count("Intel Edge Stat", {"cycle": "P2P", "company": TEST_COMPANY, "from_doctype": MR}), 1)
