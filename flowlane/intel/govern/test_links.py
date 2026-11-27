import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.demo.chains import build_p2p_chain
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company
from flowlane.intel.govern.links import mine_links

DOCTYPES = {
	"mr": "Material Request",
	"po": "Purchase Order",
	"pr": "Purchase Receipt",
	"pi": "Purchase Invoice",
	"pe": "Payment Entry",
}


class TestLinks(IntegrationTestCase):
	def setUp(self):
		ensure_test_company()
		self.since = add_to_date(now_datetime(), minutes=-1)
		self.chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01")
		self.addCleanup(frappe.db.rollback)

	def _link_pairs(self):
		names = list(self.chain.values())
		rows = frappe.get_all(
			"Intel Doc Link", filters={"from_name": ["in", names]}, fields=["from_doctype", "from_name", "to_doctype", "to_name", "company", "transition"]
		)
		return {(r.from_name, r.to_name): r for r in rows}

	def test_links_po_pr_pi_pe(self):
		mine_links(self.since)
		pairs = self._link_pairs()
		c = self.chain
		for a, b in (("mr", "po"), ("po", "pr"), ("po", "pi"), ("pr", "pi"), ("pi", "pe")):
			link = pairs.get((c[a], c[b]))
			self.assertIsNotNone(link, f"{a}->{b} not mined")
			self.assertEqual((link.from_doctype, link.to_doctype), (DOCTYPES[a], DOCTYPES[b]))
			self.assertEqual(link.company, TEST_COMPANY)
			kind = frappe.db.get_value("Intel Transition", link.transition, "kind")
			self.assertEqual(kind, "Payment Reference" if b == "pe" else "Mapper")

	def test_mining_idempotent(self):
		first = mine_links(self.since)
		self.assertGreaterEqual(first["created"], 5)
		before = frappe.db.count("Intel Doc Link")
		second = mine_links(self.since)
		self.assertEqual(second["created"], 0)
		self.assertEqual(frappe.db.count("Intel Doc Link"), before)

	def test_since_excludes_older_parents(self):
		stats = mine_links(add_to_date(now_datetime(), minutes=5))
		self.assertEqual(stats["created"], 0)
		self.assertFalse(self._link_pairs())

	def test_return_and_amend_links(self):
		other = build_p2p_chain(TEST_COMPANY, start="2026-11-10", stages=("mr", "po", "pr"))
		frappe.db.set_value("Purchase Receipt", other["pr"], "return_against", self.chain["pr"])
		frappe.db.set_value("Purchase Order", other["po"], "amended_from", self.chain["po"])
		mine_links(self.since)
		pairs = {(r.from_name, r.to_name): r for r in frappe.get_all(
			"Intel Doc Link", filters={"from_name": ["in", [self.chain["pr"], self.chain["po"]]]}, fields=["from_name", "to_name", "transition"])}
		ret = pairs[(self.chain["pr"], other["pr"])]
		amd = pairs[(self.chain["po"], other["po"])]
		self.assertEqual(frappe.db.get_value("Intel Transition", ret.transition, "kind"), "Return")
		self.assertEqual(frappe.db.get_value("Intel Transition", amd.transition, "kind"), "Amend")

	def test_reference_doctype_filter(self):
		frappe.db.set_value("Payment Entry Reference", {"parent": self.chain["pe"]}, "reference_doctype", "Sales Invoice")
		mine_links(self.since)
		self.assertNotIn((self.chain["pi"], self.chain["pe"]), self._link_pairs())
