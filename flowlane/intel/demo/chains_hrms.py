"""HRMS document builders for the payroll (HTP) and expense (EXP) demo chains.

These functions do not commit themselves, but HRMS does: `create_salary_slips_for_employees` and
`submit_salary_slips_for_employees` commit whenever `frappe.in_test` is false, and the Expense Claim workflow's custom
field is DDL (an implicit commit). Outside the test runner a `commit=False` run is therefore not a dry run.

Masters are created once per company and are idempotent. Payroll runs through HRMS itself (Payroll Entry submit
creates the slips, `submit_salary_slips` books the accrual journal, `make_bank_entry` drafts the bank journal); with
at most 30 employees HRMS runs these inline, so no background worker is needed. Expense payments use
`hrms.overrides.employee_payment_entry.get_payment_entry_for_employee`. Dates are back-dated through the documents'
own date fields.
"""

import frappe
from frappe.utils import add_days, get_first_day, get_last_day, getdate

EMPLOYEES = 12
JOINING = "2025-01-01"
COMPONENTS = {  # name -> (type, abbr, formula, account name without the company suffix)
	"Intel Basic": ("Earning", "IB", "base * 0.6", "Salary"),
	"Intel HRA": ("Earning", "IHRA", "base * 0.3", "Salary"),
	"Intel PF": ("Deduction", "IPF", "base * 0.072", "Employee Benefits Obligation"),  # 12% of basic (60% of base)
}
CLAIM_TYPES = {"Intel Travel": "Travel Expenses", "Intel Meals": "Entertainment Expenses"}
WORKFLOW = "Intel Expense Approval"
APPROVED = "Approved"
APPROVAL_CONDITION = "doc.total_claimed_amount > 0"
BANK = "Intel Demo Bank"
CLAIMS_PAYABLE = "Intel Expense Claims Payable"


def _abbr(company: str) -> str:
	return frappe.get_cached_value("Company", company, "abbr")


def acct(company: str, name: str) -> str:
	return f"{name} - {_abbr(company)}"


# ---------------------------------------------------------------- masters


def ensure_hr_masters(company: str, approver: str) -> dict:
	"""Accounts, holiday list, salary components, structure and employees of one company; returns {"employees": [...]}."""
	abbr = _abbr(company)
	bank = _ensure_account(company, BANK, "Bank Accounts", "Bank")
	payable = _ensure_account(company, CLAIMS_PAYABLE, "Accounts Payable", "Payable")
	holiday = _ensure_holiday_list(company)
	# HRMS requires a Payable payroll account and a Receivable advance account (the chart ships both untyped / Payable)
	_set_account_type(acct(company, "Payroll Payable"), "Payable")
	_set_account_type(acct(company, "Employee Advances"), "Receivable")
	frappe.db.set_value(
		"Company",
		company,
		{
			"default_bank_account": bank,
			"default_payroll_payable_account": acct(company, "Payroll Payable"),
			"default_expense_claim_payable_account": payable,
			"default_employee_advance_account": acct(company, "Employee Advances"),
			"default_holiday_list": holiday,
		},
	)
	frappe.clear_document_cache("Company", company)
	for name, (kind, short, _formula, account) in COMPONENTS.items():
		_ensure_component(name, kind, short, company, acct(company, account))
	for name, account in CLAIM_TYPES.items():
		_ensure_claim_type(name, company, acct(company, account))
	structure = _ensure_structure(company, abbr, bank)
	employees = [_ensure_employee(company, abbr, i, holiday, approver) for i in range(1, EMPLOYEES + 1)]
	return {"employees": employees, "structure": structure, "bank": bank, "payable": payable}


def _set_account_type(account: str, account_type: str) -> None:
	"""Retype a chart account only while nothing is posted to it (db write: Account validation is bypassed on purpose)."""
	if frappe.db.get_value("Account", account, "account_type") == account_type:
		return
	if frappe.db.exists("GL Entry", {"account": account}):
		frappe.throw(f"{account} already has ledger entries; set its type to {account_type} by hand before generating HR demo data")
	frappe.db.set_value("Account", account, "account_type", account_type)


def _ensure_account(company: str, name: str, parent: str, account_type: str) -> str:
	full = acct(company, name)
	if not frappe.db.exists("Account", full):
		frappe.get_doc(
			{"doctype": "Account", "account_name": name, "company": company, "parent_account": acct(company, parent), "account_type": account_type, "is_group": 0}
		).insert(ignore_permissions=True)
	return full


def _ensure_holiday_list(company: str) -> str:
	name = f"Intel Demo Holidays {_abbr(company)}"
	if not frappe.db.exists("Holiday List", name):
		frappe.get_doc({"doctype": "Holiday List", "holiday_list_name": name, "from_date": "2025-01-01", "to_date": "2027-12-31"}).insert(ignore_permissions=True)
	if frappe.db.exists("DocType", "Holiday List Assignment") and not frappe.db.exists(
		"Holiday List Assignment", {"applicable_for": "Company", "assigned_to": company, "docstatus": 1}
	):  # HRMS v16 resolves holidays through assignments
		doc = frappe.get_doc(
			{"doctype": "Holiday List Assignment", "applicable_for": "Company", "assigned_to": company, "holiday_list": name, "from_date": "2025-01-01"}
		)
		doc.flags.ignore_permissions = True
		doc.insert()
		doc.submit()
	return name


def _ensure_component(name: str, kind: str, short: str, company: str, account: str) -> None:
	if not frappe.db.exists("Salary Component", name):
		frappe.get_doc({"doctype": "Salary Component", "salary_component": name, "salary_component_abbr": short, "type": kind}).insert(ignore_permissions=True)
	doc = frappe.get_doc("Salary Component", name)
	if not any(row.company == company for row in doc.accounts):
		doc.append("accounts", {"company": company, "account": account})
		doc.save(ignore_permissions=True)


def _ensure_claim_type(name: str, company: str, account: str) -> None:
	if not frappe.db.exists("Expense Claim Type", name):
		frappe.get_doc({"doctype": "Expense Claim Type", "expense_type": name}).insert(ignore_permissions=True)
	doc = frappe.get_doc("Expense Claim Type", name)
	if not any(row.company == company for row in doc.accounts):
		doc.append("accounts", {"company": company, "default_account": account})
		doc.save(ignore_permissions=True)


def _ensure_structure(company: str, abbr: str, bank: str) -> str:
	name = f"Intel Monthly {abbr}"
	if frappe.db.exists("Salary Structure", {"name": name, "docstatus": 1}):
		return name
	rows = {"earnings": [], "deductions": []}
	for component, (kind, short, formula, _account) in COMPONENTS.items():
		key = "earnings" if kind == "Earning" else "deductions"
		rows[key].append({"salary_component": component, "abbr": short, "amount_based_on_formula": 1, "formula": formula})
	doc = frappe.get_doc(
		{"doctype": "Salary Structure", "name": name, "__newname": name, "company": company, "payroll_frequency": "Monthly", "currency": "INR", "payment_account": bank, **rows}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


def _ensure_employee(company: str, abbr: str, i: int, holiday: str, approver: str) -> str:
	first = f"Intel {abbr} Staff {i:02d}"
	name = frappe.db.get_value("Employee", {"first_name": first, "company": company})
	if name:
		return name
	doc = frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": first,
			"gender": "Female" if i % 2 else "Male",
			"date_of_birth": "1990-01-01",
			"date_of_joining": JOINING,
			"company": company,
			"holiday_list": holiday,
			"expense_approver": approver,
			"status": "Active",
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def ensure_expense_workflow() -> str:
	"""Draft -> Approved on Expense Claim; Approved (by an Expense Approver) sets approval_status and submits the claim."""
	if frappe.db.exists("Workflow", WORKFLOW):
		return WORKFLOW
	for state in ("Draft", APPROVED):
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert(ignore_permissions=True)
	if not frappe.db.exists("Workflow Action Master", "Approve"):
		frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": "Approve"}).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": WORKFLOW,
			"document_type": "Expense Claim",
			"is_active": 1,
			"workflow_state_field": "workflow_state",
			"send_email_alert": 0,
			"states": [
				{"state": "Draft", "doc_status": "0", "allow_edit": "Employee"},
				{"state": APPROVED, "doc_status": "1", "allow_edit": "Expense Approver", "update_field": "approval_status", "update_value": "Approved"},
			],
			"transitions": [
				{"state": "Draft", "action": "Approve", "next_state": APPROVED, "allowed": "Expense Approver", "allow_self_approval": 1, "condition": APPROVAL_CONDITION}
			],
		}
	).insert(ignore_permissions=True)
	return WORKFLOW


# ---------------------------------------------------------------- payroll


def assign_structure(company: str, employee: str, structure: str, base: float, day) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Salary Structure Assignment",
			"employee": employee,
			"salary_structure": structure,
			"company": company,
			"currency": "INR",
			"from_date": getdate(day),
			"base": base,
			"payroll_payable_account": acct(company, "Payroll Payable"),
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


def month_bounds(month_start) -> tuple:
	start = get_first_day(month_start)
	return start, get_last_day(start)


def run_payroll(company: str, month_start, posting, bank: str, exclude=()) -> dict:
	"""Payroll Entry for one month -> salary slips (submitted) -> accrual Journal Entry. Returns names; the bank entry is separate.

	`exclude`: employees left out of this run (paid by a direct salary slip instead)."""
	start, end = month_bounds(month_start)
	pe = frappe.get_doc(
		{
			"doctype": "Payroll Entry",
			"company": company,
			"posting_date": getdate(posting),
			"payroll_frequency": "Monthly",
			"start_date": start,
			"end_date": end,
			"currency": "INR",
			"exchange_rate": 1,
			"payroll_payable_account": acct(company, "Payroll Payable"),
			"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
			"payment_account": bank,
		}
	)
	pe.flags.ignore_permissions = True
	pe.insert()
	pe.fill_employee_details()
	if exclude:
		pe.set("employees", [row for row in pe.employees if row.employee not in exclude])
	pe.save()
	pe.submit()  # on_submit creates the slips inline (<= 30 employees)
	pe.reload()
	pe.submit_salary_slips()
	pe.reload()
	if pe.error_message:
		frappe.throw(f"Payroll {pe.name} failed: {pe.error_message}")
	slips = frappe.get_all("Salary Slip", filters={"payroll_entry": pe.name, "docstatus": 1}, pluck="name", order_by="name asc")
	accrual = _payroll_journals(pe.name, "Journal Entry")
	if len(slips) != len(pe.employees) or len(accrual) != 1:
		frappe.throw(f"Payroll {pe.name}: {len(slips)} slips for {len(pe.employees)} employees, accrual {accrual}: {pe.error_message}")
	return {"payroll_entry": pe.name, "slips": slips, "accrual": accrual[0]}


def pay_salaries(payroll_entry: str, day) -> str:
	"""The payroll's own `make_bank_entry` (a draft Bank Entry referencing the Payroll Entry), dated and submitted."""
	pe = frappe.get_doc("Payroll Entry", payroll_entry)
	je = pe.make_bank_entry()
	je.posting_date = getdate(day)
	je.cheque_no, je.cheque_date = f"SAL-{payroll_entry}", getdate(day)
	je.flags.ignore_permissions = True
	je.save()
	je.submit()
	return je.name


def _payroll_journals(payroll_entry: str, voucher_type: str) -> list[str]:
	parents = frappe.get_all(
		"Journal Entry Account", filters={"reference_type": "Payroll Entry", "reference_name": payroll_entry, "parenttype": "Journal Entry"}, pluck="parent", distinct=True
	)
	return frappe.get_all("Journal Entry", filters={"name": ["in", parents or [""]], "voucher_type": voucher_type, "docstatus": 1}, pluck="name")


def direct_slip(company: str, employee: str, month_start, posting) -> str:
	"""A salary slip made by hand, outside any payroll run."""
	start, end = month_bounds(month_start)
	doc = frappe.get_doc(
		{
			"doctype": "Salary Slip",
			"employee": employee,
			"company": company,
			"payroll_frequency": "Monthly",
			"start_date": start,
			"end_date": end,
			"posting_date": getdate(posting),
			"currency": "INR",
			"exchange_rate": 1,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


# ---------------------------------------------------------------- expense


def make_claim(company: str, employee: str, approver: str, amount: float, day, expense_type: str, advance: str | None = None) -> "frappe.model.document.Document":
	"""A draft Expense Claim (one expense row); `advance` settles a paid Employee Advance against it."""
	day = getdate(day)
	doc = frappe.get_doc(
		{
			"doctype": "Expense Claim",
			"employee": employee,
			"company": company,
			"posting_date": day,
			"expense_approver": approver,
			"approval_status": "Draft",
			"payable_account": frappe.get_cached_value("Company", company, "default_expense_claim_payable_account"),
			"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
			"expenses": [
				{
					"expense_date": day,
					"expense_type": expense_type,
					"amount": amount,
					"sanctioned_amount": amount,
					"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
				}
			],
		}
	)
	if advance:  # HRMS's own advance rows (they carry the paying Payment Entry as reference)
		from hrms.hr.doctype.expense_claim.expense_claim import get_expense_claim_advances

		get_expense_claim_advances(doc, frappe.get_doc("Employee Advance", advance))
		for row in doc.advances:
			row.allocated_amount = min(amount, row.allocated_amount)
	doc.flags.ignore_permissions = True
	doc.insert()
	return doc


def make_advance(company: str, employee: str, amount: float, day) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Employee Advance",
			"employee": employee,
			"company": company,
			"posting_date": getdate(day),
			"purpose": "Travel advance",
			"advance_amount": amount,
			"currency": "INR",
			"exchange_rate": 1,
			"advance_account": frappe.get_cached_value("Company", company, "default_employee_advance_account"),
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


def pay_employee(ref_doctype: str, ref_name: str, day) -> str:
	"""Payment Entry to the employee against an Expense Claim or Employee Advance (party_type Employee)."""
	from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee

	day = getdate(day)
	pe = get_payment_entry_for_employee(ref_doctype, ref_name)
	pe.posting_date = day
	pe.reference_no, pe.reference_date = f"EMP-{ref_name}", day
	pe.flags.ignore_permissions = True
	pe.insert()
	pe.submit()
	return pe.name


def pay_claim_by_journal(claim: str, day) -> str:
	"""A Bank Entry made by hand against an approved claim: debit the claim payable (party Employee), credit the bank."""
	doc = frappe.get_doc("Expense Claim", claim)
	day = getdate(day)
	je = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Bank Entry",
			"company": doc.company,
			"posting_date": day,
			"cheque_no": f"EXP-{claim}",
			"cheque_date": day,
			"accounts": [
				{
					"account": doc.payable_account,
					"party_type": "Employee",
					"party": doc.employee,
					"debit_in_account_currency": doc.grand_total,
					"reference_type": "Expense Claim",
					"reference_name": claim,
				},
				{"account": frappe.get_cached_value("Company", doc.company, "default_bank_account"), "credit_in_account_currency": doc.grand_total},
			],
		}
	)
	je.flags.ignore_permissions = True
	je.insert()
	je.submit()
	return je.name


def next_day(day, n: int = 1):
	return add_days(getdate(day), n)
