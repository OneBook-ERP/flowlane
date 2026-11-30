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
		cls.truth = generate.run(TEST_COMPANIES, months=1, p2p_per_company=N, o2c_per_company=N * 3, seed=7, commit=False, design=False, write_file=False, cycles=("P2P", "O2C"))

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


M, I = 10, 20


class TestGenerateMfgInv(IntegrationTestCase):
	"""MFG and INV on top of an existing P2P/O2C run, on the test companies only (rolled back)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for name, abbr in zip(TEST_COMPANIES, ("TIC", "TIC2"), strict=True):
			ensure_test_company(name, abbr)
		kw = {"months": 1, "seed": 7, "commit": False, "design": False, "write_file": False, "p2p_per_company": 4, "o2c_per_company": 4}
		generate.run(TEST_COMPANIES, cycles=("P2P", "O2C"), **kw)
		cls.before = {c: (frappe.db.count("Purchase Order", {"company": c}), frappe.db.count("Sales Order", {"company": c})) for c in TEST_COMPANIES}
		cls.truth = generate.run(TEST_COMPANIES, cycles=("MFG", "INV"), mfg_per_company=M, inv_per_company=I, **kw)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache()
		super().tearDownClass()

	def test_does_not_duplicate_p2p_o2c(self):
		for c in TEST_COMPANIES:
			self.assertEqual(self.before[c], (frappe.db.count("Purchase Order", {"company": c}), frappe.db.count("Sales Order", {"company": c})))

	def test_trading_work_orders_follow_the_planted_mix(self):
		t = self.truth["companies"][TEST_COMPANIES[0]]["mfg"]
		self.assertEqual(t["chains"], M)
		self.assertEqual(t["starts"], {"standard": 7, "backflush": 2, "direct": 1})
		self.assertEqual(frappe.db.count("Work Order", {"company": TEST_COMPANIES[0], "docstatus": 1, "status": "Completed"}), M)
		self.assertEqual(len(t["role_violation_ses"]), 1)  # scaled from 3 per 80
		for wo in t["backflush_wos"]:
			self.assertEqual(frappe.db.get_value("Work Order", wo, "skip_transfer"), 1)
			self.assertFalse(frappe.db.exists("Stock Entry", {"work_order": wo, "purpose": "Material Transfer for Manufacture"}))
			self.assertTrue(frappe.db.exists("Stock Entry", {"work_order": wo, "purpose": "Manufacture", "docstatus": 1}))
		for wo in t["direct_wos"]:
			self.assertFalse(any(frappe.db.get_value("Work Order", wo, ["production_plan", "sales_order", "material_request"])))

	def test_planted_manufacture_role_violation_is_real(self):
		t = self.truth["companies"][TEST_COMPANIES[0]]["mfg"]
		ravi = masters.user_email("Ravi")
		for se in t["role_violation_ses"]:
			self.assertEqual(frappe.db.get_value("Stock Entry", se, "purpose"), "Manufacture")
			ev = frappe.db.get_value("Intel Event", {"ref_name": se, "event": "Submitted"}, ["user", "lane"], as_dict=True)
			self.assertEqual((ev.user, ev.lane), (ravi, "Purchase"))

	def test_retail_is_all_standard(self):
		t = self.truth["companies"][TEST_COMPANIES[1]]["mfg"]
		self.assertEqual(t["starts"], {"standard": M, "backflush": 0, "direct": 0})
		self.assertEqual(t["role_violation_ses"], [])

	def test_inventory_mix_and_documents(self):
		for company in TEST_COMPANIES:
			t = self.truth["companies"][company]["inv"]
			self.assertEqual(t["kinds"], {"requested": 12, "direct": 5, "issue": 2, "recon": 1})
			for se in t["requested_transfer_ses"]:
				self.assertTrue(frappe.db.get_value("Stock Entry Detail", {"parent": se}, "material_request"))
			for se in t["direct_transfer_ses"]:
				self.assertFalse(frappe.db.get_value("Stock Entry Detail", {"parent": se}, "material_request"))
			self.assertEqual(len(t["reconciliations"]), 1)
			self.assertEqual(t["orphans"], 1)
			self.assertEqual(t["cases"], 12 + 5 + 2 + len(t["receipts"]) + 1)

	def test_z_reset_removes_demo_documents(self):
		generate.reset(TEST_COMPANIES, commit=False)
		self.assertEqual(frappe.db.count("Work Order", {"company": ["in", TEST_COMPANIES]}), 0)
		self.assertEqual(frappe.db.count("Stock Entry", {"company": ["in", TEST_COMPANIES]}), 0)


E = 10


class TestGenerateHrms(IntegrationTestCase):
	"""HTP and EXP on top of an existing P2P run, on the test companies only (rolled back). One payroll month."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for name, abbr in zip(TEST_COMPANIES, ("TIC", "TIC2"), strict=True):
			ensure_test_company(name, abbr)
		# The approval workflow adds a column to Expense Claim; that DDL would commit the test transaction, so it is made first
		from flowlane.intel.demo.chains_hrms import ensure_expense_workflow

		ensure_expense_workflow()
		frappe.db.commit()
		kw = {"months": 1, "seed": 7, "commit": False, "design": False, "write_file": False, "p2p_per_company": 3}
		generate.run(TEST_COMPANIES, cycles=("P2P",), **kw)
		cls.before = {c: frappe.db.count("Purchase Order", {"company": c}) for c in TEST_COMPANIES}
		cls.truth = generate.run(TEST_COMPANIES, cycles=("HTP", "EXP"), exp_per_company=E, **kw)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache()
		super().tearDownClass()

	def test_does_not_duplicate_other_cycles(self):
		for c in TEST_COMPANIES:
			self.assertEqual(self.before[c], frappe.db.count("Purchase Order", {"company": c}))

	def test_payroll_runs_through_hrms(self):
		for company in TEST_COMPANIES:
			t = self.truth["companies"][company]["htp"]
			self.assertEqual(len(t["payroll_entries"]), 1)
			run = t["payroll_entries"][0]
			self.assertEqual(frappe.db.count("Salary Slip", {"payroll_entry": run, "docstatus": 1}), t["slips"])
			self.assertEqual(t["slips"] + len(t["direct_slips"]), 12)
			for je, voucher in ((t["accrual_entries"][0], "Journal Entry"), (t["bank_entries"][0], "Bank Entry")):
				self.assertEqual(frappe.db.get_value("Journal Entry", je, ["voucher_type", "docstatus"]), (voucher, 1))
				self.assertEqual(frappe.db.get_value("Journal Entry Account", {"parent": je, "reference_type": "Payroll Entry"}, "reference_name"), run)
			self.assertEqual(len(t["assignments"]), 12)
			self.assertEqual(t["cases"], 1 + 12 + len(t["direct_slips"]))

	def test_planted_payroll_deviations(self):
		trading, retail = (self.truth["companies"][c]["htp"] for c in TEST_COMPANIES)
		self.assertEqual(len(trading["direct_slips"]), 2)
		for slip in trading["direct_slips"]:
			self.assertFalse(frappe.db.get_value("Salary Slip", slip, "payroll_entry"))
		self.assertEqual(trading["role_violation_jes"], [])
		self.assertEqual(retail["role_violation_jes"], retail["bank_entries"])  # one month: min(3, 1) bank entry by Hema
		hema = masters.user_email("Hema")
		self.assertEqual(frappe.db.get_value("Intel Event", {"ref_name": retail["bank_entries"][0], "event": "Submitted"}, ["user", "lane"]), (hema, "HR"))
		accrual = frappe.db.get_value("Intel Event", {"ref_name": trading["accrual_entries"][0], "event": "Submitted"}, "user")
		self.assertEqual(accrual, hema)  # booked inside Hema's slip submission, as capture records it

	def test_expense_flows(self):
		for company in TEST_COMPANIES:
			t = self.truth["companies"][company]["exp"]
			self.assertEqual(t["kinds"], {"claim": 7, "advance": 2, "journal": 1})
			for claim in t["pe_claims"]:
				self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_doctype": "Expense Claim", "reference_name": claim, "docstatus": 1}))
				self.assertEqual(frappe.db.get_value("Expense Claim", claim, "status"), "Paid")
			for claim in t["advance_claims"]:
				self.assertTrue(frappe.db.get_value("Expense Claim Advance", {"parent": claim}, "employee_advance"))
			for je in t["journal_jes"]:
				self.assertEqual(frappe.db.get_value("Journal Entry", je, "voucher_type"), "Bank Entry")
			for advance in t["advances"]:
				pe = frappe.db.get_value("Payment Entry Reference", {"reference_doctype": "Employee Advance", "reference_name": advance}, "parent")
				self.assertEqual(frappe.db.get_value("Payment Entry", pe, "party_type"), "Employee")

	def test_planted_approval_bypass(self):
		trading, retail = (self.truth["companies"][c]["exp"] for c in TEST_COMPANIES)
		self.assertEqual(len(trading["approval_bypass_claims"]), 4)
		self.assertEqual(retail["approval_bypass_claims"], [])
		for claim in trading["approval_bypass_claims"]:
			self.assertEqual(frappe.db.get_value("Expense Claim", claim, ["docstatus", "workflow_state"]), (1, "Draft"))
			self.assertFalse(frappe.db.exists("Intel Event", {"ref_name": claim, "event": "State Changed"}))
		approved = set(trading["pe_claims"]) - set(trading["approval_bypass_claims"])
		for claim in approved:
			self.assertEqual(frappe.db.get_value("Expense Claim", claim, ["workflow_state", "approval_status"]), ("Approved", "Approved"))


class TestGenerateCrm(IntegrationTestCase):
	"""LEAD and DEAL (Frappe CRM) at a fifth of the demo size, on the test companies only (rolled back)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for name, abbr in zip(TEST_COMPANIES, ("TIC", "TIC2"), strict=True):
			ensure_test_company(name, abbr)
		# Quotation.crm_deal is a custom field (DDL commits the transaction), so it is made first
		from flowlane.intel.demo.chains_crm import ensure_crm_masters

		ensure_crm_masters()
		frappe.db.commit()
		cls.quotes_before = frappe.db.count("Sales Order")
		kw = {"months": 6, "seed": 7, "commit": False, "design": False, "write_file": False}
		cls.truth = generate.run(TEST_COMPANIES, cycles=("LEAD", "DEAL"), crm_scale=0.2, **kw)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache()
		super().tearDownClass()

	def test_leads_and_deals_with_logs(self):
		from flowlane.intel import status

		for company in TEST_COMPANIES:
			crm = self.truth["companies"][company]["crm"]
			abbr = frappe.get_cached_value("Company", company, "abbr")
			self.assertEqual(frappe.db.count("CRM Lead", {"first_name": "Intel Demo", "last_name": abbr}), crm["leads"])
			self.assertEqual(frappe.db.count("CRM Deal", {"first_name": "Intel Demo", "last_name": abbr}), crm["deals"])
			for lead in crm["converted_leads"]:
				self.assertEqual(frappe.db.get_value("CRM Lead", lead, ["status", "converted"]), ("Qualified", 1))
				self.assertTrue(frappe.db.exists("CRM Deal", {"lead": lead}))
			names = frappe.get_all("CRM Deal", filters={"last_name": abbr}, pluck="name")
			for visits in status.walks("CRM Deal", names).values():
				self.assertTrue(all(v.logged for v in visits))  # every deal move is logged
				self.assertEqual(visits, sorted(visits, key=lambda v: v.ts))

	def test_planted_crm_deviations(self):
		from flowlane.intel import status

		trading, retail = (self.truth["companies"][c]["crm"] for c in TEST_COMPANIES)
		for deal in trading["jump_deals"]:
			walk = [v.status for v in status.walks("CRM Deal", [deal])[deal]]
			self.assertEqual(walk[-1], "Won")
			self.assertNotIn("Proposal/Quotation", walk)
		for lead in retail["early_leads"]:
			walk = status.walks("CRM Lead", [lead])[lead]
			self.assertEqual([(v.status, v.logged) for v in walk][-2:], [("Contacted", True), ("Qualified", False)])
		foreign = masters.user_email("Mohan")
		for deal in trading["foreign_deals"]:
			self.assertIn(foreign, [v.user for v in status.walks("CRM Deal", [deal])[deal]])

	def test_quotations_stay_quotations(self):
		for company in TEST_COMPANIES:
			for q in self.truth["companies"][company]["crm"]["quotations"]:
				self.assertEqual(frappe.db.get_value("Quotation", q, ["docstatus", "company"]), (1, company))
				self.assertTrue(frappe.db.get_value("Quotation", q, "crm_deal"))
		self.assertEqual(frappe.db.count("Sales Order"), self.quotes_before)
