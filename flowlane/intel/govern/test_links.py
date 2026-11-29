import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.demo.chains import build_p2p_chain
from flowlane.intel.design.testing import TEST_COMPANY, ensure_test_company
from flowlane.intel.extract.runner import run_extraction
from flowlane.intel.govern.links import _pairs, mine_links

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
		for a, b in (("mr", "po"), ("po", "pr"), ("pr", "pi"), ("pi", "pe")):
			link = pairs.get((c[a], c[b]))
			self.assertIsNotNone(link, f"{a}->{b} not mined")
			self.assertEqual((link.from_doctype, link.to_doctype), (DOCTYPES[a], DOCTYPES[b]))
			self.assertEqual(link.company, TEST_COMPANY)
			kind = frappe.db.get_value("Intel Transition", link.transition, "kind")
			self.assertEqual(kind, "Payment Reference" if b == "pe" else "Mapper")

	def test_mining_idempotent(self):
		first = mine_links(self.since)
		self.assertGreaterEqual(first["created"], 4)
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

	def _header_link_fixture(self):
		spec = frappe.get_doc(
			{
				"doctype": "Intel Link Spec",
				"child_doctype": "Purchase Receipt",
				"name_field": "return_against",
				"kind": "Header Link",
				"source_doctype": "Purchase Receipt",
				"custom": 1,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)
		run_extraction()
		other = build_p2p_chain(TEST_COMPANY, start="2026-11-10", stages=("mr", "po", "pr"))
		frappe.db.set_value("Purchase Receipt", other["pr"], "return_against", self.chain["pr"])
		return spec, other

	def _header_pairs(self):
		tr = frappe.get_doc("Intel Transition", {"kind": "Header Link", "method": ["like", "linkspec:Header Link:Purchase Receipt.return_against%"]})
		return {(p["from_name"], p["to_name"]) for p in _pairs(tr, None)}

	def test_header_link_mined(self):
		_, other = self._header_link_fixture()
		self.assertIn((self.chain["pr"], other["pr"]), self._header_pairs())
		stats = mine_links(self.since)
		self.assertGreaterEqual(stats["transitions"], 1)
		self.assertTrue(frappe.db.exists("Intel Doc Link", {"from_name": self.chain["pr"], "to_name": other["pr"]}))

	def test_pair_mined_by_mapper_and_header_link_keeps_the_mapper_kind(self):
		frappe.get_doc(
			{
				"doctype": "Intel Link Spec",
				"child_doctype": "Purchase Receipt Item",
				"name_field": "purchase_order",
				"kind": "Header Link",
				"source_doctype": "Purchase Order",
				"target_doctype": "Purchase Receipt",
				"custom": 1,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)
		run_extraction()
		self.assertTrue(frappe.db.exists("Intel Transition", {"kind": "Header Link", "from_doctype": "Purchase Order", "to_doctype": "Purchase Receipt", "active": 1}))
		frappe.db.delete("Intel Doc Link", {"from_name": self.chain["po"]})
		mine_links(self.since)
		link = self._link_pairs()[(self.chain["po"], self.chain["pr"])]
		self.assertEqual(frappe.db.get_value("Intel Transition", link.transition, "kind"), "Mapper")

	def test_header_link_cancelled_source(self):
		_, other = self._header_link_fixture()
		frappe.db.set_value("Purchase Receipt", other["pr"], "docstatus", 2)
		self.assertNotIn((self.chain["pr"], other["pr"]), self._header_pairs())

	def test_reference_doctype_filter(self):
		frappe.db.set_value("Payment Entry Reference", {"parent": self.chain["pe"]}, "reference_doctype", "Sales Invoice")
		mine_links(self.since)
		self.assertNotIn((self.chain["pi"], self.chain["pe"]), self._link_pairs())


class TestSubtypeLinks(IntegrationTestCase):
	def setUp(self):
		from flowlane.intel import test_nodes as tn

		ensure_test_company()
		self.addCleanup(frappe.db.rollback)
		self.tn = tn
		tn.make_mfg_cycle()
		self.since = add_to_date(now_datetime(), minutes=-1)

	def test_link_stores_subtypes_read_from_documents(self):
		tn = self.tn
		transfer = tn.raw_doc(tn.SE, TEST_COMPANY, purpose=tn.MTFM)
		manufacture = tn.raw_doc(tn.SE, TEST_COMPANY, purpose=tn.MANUFACTURE)
		row = frappe.new_doc("Stock Entry Detail")
		row.update({"parent": manufacture, "parenttype": tn.SE, "parentfield": "items", "idx": 1, "against_stock_entry": transfer})
		row.name = frappe.generate_hash(length=10)
		row.db_insert()
		mine_links(self.since)
		link = frappe.get_all("Intel Doc Link", filters={"from_name": transfer, "to_name": manufacture}, fields=["name", "from_subtype", "to_subtype"])
		self.assertEqual([(link[0].from_subtype, link[0].to_subtype)], [(tn.MTFM, tn.MANUFACTURE)])
		frappe.db.set_value(tn.SE, manufacture, "purpose", "Repack")  # sub-type changed after mining: the link follows
		mine_links(self.since)
		self.assertEqual(frappe.db.get_value("Intel Doc Link", link[0].name, "to_subtype"), "Repack")

	def test_plain_links_carry_no_subtype(self):
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01", stages=("mr", "po", "pr"))
		mine_links(self.since)
		row = frappe.get_all("Intel Doc Link", filters={"to_name": chain["pr"]}, fields=["from_subtype", "to_subtype"])
		self.assertEqual([(r.from_subtype, r.to_subtype) for r in row], [(None, None)])


def _code_transition(frm, to, child, field, custom):
	method = f"code:fixture.{frm}.{to}:{int(custom)}"
	return frappe.get_doc(
		{
			"doctype": "Intel Transition",
			"fingerprint": frappe.generate_hash(length=40),
			"from_doctype": frm,
			"to_doctype": to,
			"kind": "Code",
			"method": method,
			"link_child_doctype": child,
			"link_field": field,
			"is_custom_app": int(custom),
			"active": 1,
		}
	).insert(ignore_permissions=True)


class TestCodeLinks(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)

	def test_only_custom_code_edges_mined(self):
		from flowlane.intel.govern.links import _groups

		_code_transition("Sales Order", "Material Request", "Material Request Item", "sales_order", True)
		_code_transition("Work Order", "Stock Entry", "Stock Entry", "work_order", False)
		groups = _groups()
		self.assertIn(("Sales Order", "Material Request", "Code"), groups)
		self.assertNotIn(("Work Order", "Stock Entry", "Code"), groups)

	def test_custom_code_pair_keeps_the_mapper_kind(self):
		ensure_test_company()
		since = add_to_date(now_datetime(), minutes=-1)
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01")
		code = _code_transition("Material Request", "Purchase Order", "Purchase Order Item", "material_request", True)
		mine_links(since)
		transition = frappe.db.get_value("Intel Doc Link", {"from_name": chain["mr"], "to_name": chain["po"]}, "transition")
		self.assertNotEqual(transition, code.name)
		self.assertEqual(frappe.db.get_value("Intel Transition", transition, "kind"), "Mapper")


class TestCodeLinkFields(IntegrationTestCase):
	"""A Code edge is mined only through a field that really points at its source."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.since = add_to_date(now_datetime(), minutes=-1)

	def _mined(self, frm, to, field, custom=True):
		from flowlane.intel.extract.code_edges import code_link

		child, link_field, condition = code_link(frm, to, field)
		tr = _code_transition(frm, to, child, link_field, custom)
		frappe.db.set_value("Intel Transition", tr.name, "condition_text", condition)
		mine_links(self.since)
		return tr, frappe.get_all("Intel Doc Link", filters={"transition": tr.name}, fields=["from_name", "to_name"])

	def test_code_link_requires_link_to_source(self):
		from flowlane.intel.extract.code_edges import code_link

		self.assertEqual(code_link("Sales Order", "Material Request", "items.sales_order"), ("Material Request Item", "sales_order", ""))
		# a Link to another DocType is not a reference to the source
		self.assertEqual(code_link("Purchase Order", "Material Request", "items.sales_order"), (None, "sales_order", ""))
		self.assertEqual(code_link("Sales Order", "Material Request", "nope.sales_order"), (None, "sales_order", ""))
		# Code is the only kind covering Project -> Task: its links are stored under the Code transition
		ensure_test_company()
		project = frappe.get_doc({"doctype": "Project", "project_name": "Intel Code Test", "company": TEST_COMPANY}).insert(ignore_permissions=True)
		task = frappe.get_doc({"doctype": "Task", "subject": "Intel code task", "project": project.name}).insert(ignore_permissions=True)
		_tr, links = self._mined("Project", "Task", "project")
		self.assertEqual([(x.from_name, x.to_name) for x in links], [(project.name, task.name)])

	def test_code_dynamic_link_filtered(self):
		from flowlane.intel.extract.code_edges import code_link

		self.assertEqual(code_link("Customer", "ToDo", "reference_name"), ("ToDo", "reference_name", "doctype_field=reference_type"))
		customer = frappe.db.get_value("Customer", {}, "name")
		row = {"doctype": "ToDo", "description": "intel code test", "reference_name": customer}
		real = frappe.get_doc({**row, "reference_type": "Customer"}).insert(ignore_permissions=True)
		# same name under another DocType: must not be read as a Customer reference
		other = frappe.get_doc({**row, "reference_type": "Supplier", "name": frappe.generate_hash(length=10)})
		other.db_insert()  # skips link validation: the Supplier need not exist for the collision
		_tr, links = self._mined("Customer", "ToDo", "reference_name")
		self.assertEqual({x.to_name for x in links}, {real.name})

	def test_code_data_field_not_mined(self):
		from flowlane.intel.extract.code_edges import code_link
		from flowlane.intel.govern.links import _groups

		child, field, _condition = code_link("Sales Order", "Material Request", "items.item_name")
		self.assertEqual((child, field), (None, "item_name"))
		tr = _code_transition("Sales Order", "Material Request", child, field, True)
		mined = {t.name for group in _groups().values() for t in group}
		self.assertNotIn(tr.name, mined)


class TestHrmsLinks(IntegrationTestCase):
	"""HRMS references: journal rows pointing at payroll / expense documents, employee payments. Bare rows, rolled back."""

	def setUp(self):
		from flowlane.intel import test_nodes as tn
		from flowlane.intel.catalog.seed import ensure_catalog

		ensure_test_company()
		ensure_catalog()
		run_extraction()
		self.addCleanup(frappe.db.rollback)
		self.tn = tn
		self.since = add_to_date(now_datetime(), minutes=-1)

	def _journal(self, references: list, voucher_type: str = "Journal Entry") -> str:
		je = self.tn.raw_doc("Journal Entry", TEST_COMPANY, voucher_type=voucher_type)
		for idx, (doctype, name) in enumerate(references or [(None, None)], start=1):
			row = frappe.new_doc("Journal Entry Account")
			row.update({"parent": je, "parenttype": "Journal Entry", "parentfield": "accounts", "idx": idx, "reference_type": doctype, "reference_name": name})
			row.name = frappe.generate_hash(length=10)
			row.db_insert()
		return je

	def _owners(self, doc) -> list:
		from flowlane.intel.govern import cases

		return [c for c in ("P2P", "O2C", "MFG", "INV", "HTP", "EXP") if cases.Membership(c).claims(doc)]

	def test_unreferenced_bank_entry_in_no_cycle(self):
		je = self._journal([], "Bank Entry")
		self.assertEqual(self._owners(("Journal Entry", je)), [])

	def test_journal_owned_by_its_reference(self):
		payroll = self.tn.raw_doc("Payroll Entry", TEST_COMPANY)
		claim = self.tn.raw_doc("Expense Claim", TEST_COMPANY)
		self.assertEqual(self._owners(("Journal Entry", self._journal([("Payroll Entry", payroll)], "Bank Entry"))), ["HTP"])
		self.assertEqual(self._owners(("Journal Entry", self._journal([("Expense Claim", claim)], "Bank Entry"))), ["EXP"])
		# both references: one owner, payroll wins (nodes.CHILD_FILTERS)
		both = self._journal([("Payroll Entry", payroll), ("Expense Claim", claim)])
		self.assertEqual(self._owners(("Journal Entry", both)), ["HTP"])

	def test_employee_payment_of_payroll_journal_not_expense(self):
		from flowlane.intel.govern import cases

		payroll = self.tn.raw_doc("Payroll Entry", TEST_COMPANY)
		accrual = self._journal([("Payroll Entry", payroll)])
		pe = self.tn.raw_doc("Payment Entry", TEST_COMPANY, party_type="Employee", payment_type="Pay")
		row = frappe.new_doc("Payment Entry Reference")
		row.update({"parent": pe, "parenttype": "Payment Entry", "parentfield": "references", "idx": 1, "reference_doctype": "Journal Entry", "reference_name": accrual})
		row.name = frappe.generate_hash(length=10)
		row.db_insert()
		mine_links(self.since)
		self.assertEqual(self._owners(("Payment Entry", pe)), [])
		cases.build_cases("EXP", company=TEST_COMPANY)
		self.assertFalse(frappe.db.exists("Intel Case", {"cycle": "EXP", "anchor_name": ["in", [pe, accrual]]}))

	def test_unallocated_advance_row_not_mined(self):
		advance, other = (self.tn.raw_doc("Employee Advance", TEST_COMPANY) for _ in range(2))
		claim = self.tn.raw_doc("Expense Claim", TEST_COMPANY)
		for idx, (name, allocated) in enumerate(((advance, 500), (other, 0)), start=1):
			row = frappe.new_doc("Expense Claim Advance")
			row.update({"parent": claim, "parenttype": "Expense Claim", "parentfield": "advances", "idx": idx, "employee_advance": name, "allocated_amount": allocated, "unclaimed_amount": 500})
			row.name = frappe.generate_hash(length=10)
			row.db_insert()
		mine_links(self.since)
		self.assertEqual(frappe.get_all("Intel Doc Link", filters={"to_name": claim}, pluck="from_name"), [advance])

	def test_je_multi_reference(self):
		first, second = (self.tn.raw_doc("Payroll Entry", TEST_COMPANY) for _ in range(2))
		claim = self.tn.raw_doc("Expense Claim", TEST_COMPANY)
		# two rows for the first payroll (debit and credit), one for the second, one for a claim, one ERPNext reference
		invoice = frappe.db.get_value("Sales Invoice", {"docstatus": 1}, "name")
		je = self._journal([("Payroll Entry", first), ("Payroll Entry", first), ("Payroll Entry", second), ("Expense Claim", claim), ("Sales Invoice", invoice)])
		mine_links(self.since)
		rows = frappe.get_all("Intel Doc Link", filters={"to_name": je}, fields=["from_doctype", "from_name", "to_doctype", "to_subtype", "transition"])
		self.assertEqual(
			sorted((r.from_doctype, r.from_name) for r in rows),
			sorted([("Payroll Entry", first), ("Payroll Entry", second), ("Expense Claim", claim)]),
		)
		self.assertEqual({r.to_subtype for r in rows}, {"Journal Entry"})
		self.assertEqual({frappe.db.get_value("Intel Transition", r.transition, "kind") for r in rows}, {"Payment Reference"})
		self.assertEqual(mine_links(self.since)["created"], 0)

	def test_employee_pe_no_reference(self):
		from flowlane.intel.govern import cases

		pe = self.tn.raw_doc("Payment Entry", TEST_COMPANY, party_type="Employee", payment_type="Pay")
		mine_links(self.since)
		self.assertFalse(frappe.db.exists("Intel Doc Link", {"to_name": pe}))
		self.assertFalse(frappe.db.exists("Intel Doc Link", {"from_name": pe}))
		for cycle in ("P2P", "O2C"):
			self.assertFalse(cases.Membership(cycle).claims(("Payment Entry", pe)), cycle)
		self.assertTrue(cases.Membership("EXP").claims(("Payment Entry", pe)))
		cases.build_cases("EXP", company=TEST_COMPANY)
		self.assertTrue(frappe.db.exists("Intel Case", {"cycle": "EXP", "anchor_doctype": "Payment Entry", "anchor_name": pe}))
		for cycle in ("P2P", "O2C"):
			cases.build_cases(cycle, company=TEST_COMPANY)
		self.assertEqual(frappe.get_all("Intel Case", filters={"anchor_name": pe}, pluck="cycle"), ["EXP"])
