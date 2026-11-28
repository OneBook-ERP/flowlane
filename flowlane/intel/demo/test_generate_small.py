"""Small-N run of the demo generator on the dedicated TEST companies (never the Demo companies); fully rolled back."""

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.demo import generate, masters
from flowlane.intel.design.testing import TEST_COMPANIES, ensure_test_company

N = 6


class TestGenerateSmall(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for name, abbr in zip(TEST_COMPANIES, ("TIC", "TIC2"), strict=True):
			ensure_test_company(name, abbr)
		frappe.db.set_default(generate.MARKER.format(frappe.scrub(TEST_COMPANIES[0])), "")
		cls.truth = generate.run(TEST_COMPANIES, months=1, p2p_per_company=N, o2c_per_company=N * 3, seed=7, commit=False, design=False, write_file=False)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache()
		super().tearDownClass()

	def test_test_companies_only(self):
		self.assertEqual(set(self.truth["companies"]), set(TEST_COMPANIES))

	def test_chains_and_counts(self):
		t = self.truth["companies"][TEST_COMPANIES[0]]
		self.assertEqual(t["chains"], N)
		self.assertEqual(sum(t["starts"].values()), N)
		self.assertEqual(t["documents"]["Purchase Order"], N)
		self.assertEqual(frappe.db.count("Purchase Order", {"company": TEST_COMPANIES[0], "docstatus": 1}), N)
		self.assertGreater(t["events"], N * 4)
		retail = self.truth["companies"][TEST_COMPANIES[1]]
		self.assertEqual(retail["skip_pr_pct"], 0)
		self.assertFalse(retail["role_violation_pos"] or retail["approval_bypass_pos"])

	def test_planted_violations_are_real(self):
		t = self.truth["companies"][TEST_COMPANIES[0]]
		self.assertTrue(t["role_violation_pos"] and t["approval_bypass_pos"])
		arjun = masters.user_email("Arjun")
		for po in t["role_violation_pos"]:
			self.assertEqual(frappe.db.get_value("Purchase Order", po, "owner"), arjun)
			self.assertEqual(frappe.db.get_value("Intel Event", {"ref_name": po, "event": "Submitted"}, "user"), arjun)
		for po in t["approval_bypass_pos"]:
			self.assertGreater(frappe.db.get_value("Purchase Order", po, "grand_total"), masters.APPROVAL_LIMIT)
			self.assertFalse(frappe.db.exists("Intel Event", {"ref_name": po, "event": "State Changed"}))
		approved = frappe.get_all("Intel Event", filters={"ref_doctype": "Purchase Order", "workflow_state": "Approved", "event": "State Changed"}, pluck="ref_name")
		self.assertTrue(approved)
		self.assertFalse(set(approved) & set(t["approval_bypass_pos"]))

	def test_events_are_backdated_and_exact(self):
		rows = frappe.get_all("Intel Event", filters={"company": TEST_COMPANIES[0]}, fields=["ts", "ts_quality", "lane"])
		self.assertTrue(rows)
		self.assertTrue(all(r.ts_quality == "Exact" for r in rows))
		self.assertTrue(all(str(r.ts)[:10] >= self.truth["window"]["start"] for r in rows))

	def test_o2c_chains_and_planted_deviations(self):
		trading, retail = (self.truth["companies"][c]["o2c"] for c in TEST_COMPANIES)
		self.assertEqual(trading["chains"], N * 3)
		self.assertEqual(frappe.db.count("Sales Order", {"company": TEST_COMPANIES[0], "customer": masters.O2C_CUSTOMER, "docstatus": 1}), N * 3)
		self.assertTrue(trading["sibf_sis"] and trading["role_violation_sos"])
		self.assertEqual(retail["starts"]["quotation"], 0)
		self.assertEqual((retail["sibf_pct"], retail["role_violation_sos"]), (0, []))
		ravi = masters.user_email("Ravi")
		for so in trading["role_violation_sos"]:
			self.assertEqual(frappe.db.get_value("Sales Order", so, "owner"), ravi)
			self.assertEqual(frappe.db.get_value("Intel Event", {"ref_name": so, "event": "Submitted"}, "lane"), "Purchase")
		for si in trading["sibf_sis"]:  # billed from the order: no delivery note on the invoice rows
			self.assertFalse(frappe.db.get_value("Sales Invoice Item", {"parent": si}, "delivery_note"))
			self.assertTrue(frappe.db.get_value("Sales Invoice Item", {"parent": si}, "sales_order"))

	def test_o2c_only_run_does_not_duplicate_p2p(self):
		before = frappe.db.count("Purchase Order", {"company": TEST_COMPANIES[0]})
		for company in TEST_COMPANIES:  # forget only the O2C marker: a fresh O2C run beside the existing P2P data
			frappe.db.set_default(generate.O2C_MARKER.format(frappe.scrub(company)), "")
		again = generate.run(TEST_COMPANIES, months=1, p2p_per_company=N, o2c_per_company=N * 3, seed=7, commit=False, design=False, write_file=False, cycles=("O2C",))
		self.assertEqual(frappe.db.count("Purchase Order", {"company": TEST_COMPANIES[0]}), before)
		self.assertTrue(again["companies"])
		self.assertEqual(frappe.db.count("Sales Order", {"company": TEST_COMPANIES[0], "customer": masters.O2C_CUSTOMER}), N * 6)

	def test_z_reset_removes_demo_documents(self):
		generate.reset(TEST_COMPANIES, commit=False)
		self.assertEqual(frappe.db.count("Purchase Order", {"company": ["in", TEST_COMPANIES], "supplier": ["in", masters.SUPPLIERS]}), 0)
		self.assertEqual(frappe.db.count("Intel Event", {"company": ["in", TEST_COMPANIES], "user": ["like", f"%@{masters.DOMAIN}"]}), 0)
		self.assertEqual(frappe.db.count("Sales Order", {"company": ["in", TEST_COMPANIES], "customer": masters.O2C_CUSTOMER}), 0)
