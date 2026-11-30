"""Demo masters: companies, users with lanes, suppliers/items, fiscal years and the PO Approval workflow. Idempotent; never commits."""

import frappe
from frappe.utils import add_months, getdate

from flowlane.intel.demo.chains import ensure_customer, ensure_item, ensure_supplier

WORKFLOW = "PO Approval"
APPROVAL_LIMIT = 50000
APPROVAL_CONDITION = f"doc.grand_total > {APPROVAL_LIMIT}"
SUPPLIERS = tuple(f"Demo Supplier {c}" for c in "ABCDEF")
STOCK_ITEMS = ("Demo Steel Rod", "Demo Copper Wire", "Demo Packing Crates", "Demo Fasteners")
SERVICE_ITEMS = ("Demo Freight Service", "Demo Calibration Service")
O2C_ITEMS = ("Demo Widget Alpha", "Demo Widget Beta", "Demo Widget Gamma")
O2C_CUSTOMER = "Demo O2C Customer"
O2C_STOCK_QTY = 30000
DOMAIN = "intel-demo.example.com"

# first_name -> (roles, lane). Arjun's Purchase User is NOT granted: his planted PO submits are technical (see generate).
USERS = {
	"Ravi": (("Purchase User",), "Purchase"),
	"Meena": (("Accounts User",), "Accounts"),
	"Arjun": (("Stock User",), "Stock"),
	"Neha": (("Sales User",), None),
	"Priya": (("Purchase Manager", "Purchase User"), "Purchase"),
	# O2C: Sana does the normal sales work (Sales lane). Neha stays unmapped (ruling R24), so O2C role exceptions are
	# Ravi's planted Sales Orders plus the P2P-sourced Sales Orders Neha made for purchasing (see ground_truth).
	"Sana": (("Sales User",), "Sales"),
	# Manufacturing: Mohan plans and runs the work orders (Manufacturing lane).
	"Mohan": (("Manufacturing User", "Manufacturing Manager"), "Manufacturing"),
	# Payroll and expense (hrms): Hema runs payroll (HR lane), Kiran files claims and advances (Employee lane), Asha
	# approves them (Expense Approver lane). Ravi stays Purchase-only: as a claimant every claim would be a Role exception.
	"Hema": (("HR Manager", "HR User"), "HR"),
	"Kiran": (("Employee",), "Employee"),
	"Asha": (("Expense Approver",), "Expense Approver"),
	# Frappe CRM: Rhea owns Demo Retail Co's leads and deals (Sales lane there; default company Demo Retail Co, so the CRM
	# owner rule puts her records in Retail). Sana owns Trading's.
	"Rhea": (("Sales User",), "Sales"),
}


def user_email(first_name: str) -> str:
	return f"{first_name.lower()}@{DOMAIN}"


def ensure_company(name: str, abbr: str) -> str:
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{"doctype": "Company", "company_name": name, "abbr": abbr, "default_currency": "INR", "country": "India"}
		).insert(ignore_permissions=True)
	return name


def ensure_fiscal_years(start) -> None:
	"""Make sure a Fiscal Year covers `start` and today (calendar-year fiscal years, the site default)."""
	for year in {getdate(start).year, getdate().year}:
		if not frappe.db.exists("Fiscal Year", str(year)):
			frappe.get_doc(
				{"doctype": "Fiscal Year", "year": str(year), "year_start_date": f"{year}-01-01", "year_end_date": f"{year}-12-31"}
			).insert(ignore_permissions=True)


def _insert_user(email: str, first: str, roles) -> None:
	"""The User hook enqueues a contact job; run it inline (as during install) so a congested queue cannot block the demo."""
	was = frappe.flags.in_install
	frappe.flags.in_install = True
	try:
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": first,
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": r} for r in roles],
			}
		).insert(ignore_permissions=True)
	finally:
		frappe.flags.in_install = was


def ensure_users(window_start) -> dict[str, str]:
	"""Create the demo users and their Intel User Lane rows; returns {first_name: email}."""
	out = {}
	for first, (roles, lane) in USERS.items():
		roles = tuple(r for r in roles if frappe.db.exists("Role", r))  # HR roles exist only with hrms installed
		email = user_email(first)
		out[first] = email
		if not frappe.db.exists("User", email):
			_insert_user(email, first, roles)
		elif set(roles) - set(frappe.get_roles(email)):
			frappe.get_doc("User", email).add_roles(*roles)
		if lane and not frappe.db.exists("Intel User Lane", {"user": email, "lane": lane}):
			frappe.get_doc(
				{"doctype": "Intel User Lane", "user": email, "lane": lane, "valid_from": getdate(window_start)}
			).insert(ignore_permissions=True)
	return out


def ensure_masters() -> dict:
	for name in SUPPLIERS:
		ensure_supplier(name)
	for code in STOCK_ITEMS:
		ensure_item(code)
	for code in SERVICE_ITEMS:
		ensure_item(code, is_stock_item=0)
	for code in O2C_ITEMS:
		ensure_item(code)
	return {
		"suppliers": list(SUPPLIERS),
		"stock_items": list(STOCK_ITEMS),
		"service_items": list(SERVICE_ITEMS),
		"customer": ensure_customer(),
		"o2c_customer": ensure_customer(O2C_CUSTOMER),
		"o2c_items": list(O2C_ITEMS),
	}


def ensure_po_workflow() -> str:
	"""Draft -> Pending Approval -> Approved on Purchase Order; the approval step carries the >50,000 condition."""
	if frappe.db.exists("Workflow", WORKFLOW):
		return WORKFLOW
	for state in ("Draft", "Pending Approval", "Approved"):
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert(ignore_permissions=True)
	for action in ("Request Approval", "Approve"):
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": WORKFLOW,
			"document_type": "Purchase Order",
			"is_active": 1,
			"workflow_state_field": "workflow_state",
			"send_email_alert": 0,
			"states": [
				{"state": "Draft", "doc_status": "0", "allow_edit": "Purchase User"},
				{"state": "Pending Approval", "doc_status": "0", "allow_edit": "Purchase User"},
				{"state": "Approved", "doc_status": "1", "allow_edit": "Purchase Manager"},
			],
			"transitions": [
				{"state": "Draft", "action": "Request Approval", "next_state": "Pending Approval", "allowed": "Purchase User", "allow_self_approval": 1},
				{
					"state": "Pending Approval",
					"action": "Approve",
					"next_state": "Approved",
					"allowed": "Purchase Manager",
					"allow_self_approval": 1,
					"condition": APPROVAL_CONDITION,
				},
			],
		}
	).insert(ignore_permissions=True)
	return WORKFLOW


def window_start(months: int):
	return add_months(getdate(), -months)
