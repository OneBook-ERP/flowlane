"""Never-reused IDs of the requirement register (standard §5): client codes, requirement and gap element IDs."""

import re

import frappe
from frappe.model.naming import getseries

CODE_RE = r"^[A-Z][A-Z0-9]{1,7}$"
RESERVED = ("STD",)  # standard tests STD-<CYCLE>-T-xx (Plan 12)
SETTINGS = "Intel Settings"
REQUIREMENT = "Intel Requirement"


def check_code(code: str) -> str:
	code = (code or "").strip()
	if not re.match(CODE_RE, code):
		frappe.throw(frappe._("Client code {0} must be 2–8 capitals or digits starting with a letter").format(code or "-"))
	if code in RESERVED:
		frappe.throw(frappe._("Client code {0} is reserved for standard tests").format(code))
	return code


def client_code(company: str) -> str:
	code = frappe.db.get_value(
		"Intel Client Code", {"parent": SETTINGS, "parenttype": SETTINGS, "company": company}, "client_code"
	)
	if not code:
		frappe.throw(frappe._("Set a client code for {0} in Intel Settings").format(company))
	return code


def validate_settings(doc) -> None:
	"""Intel Settings validate: codes well formed, one per company, unique, and locked once requirements use them."""
	seen_company, seen_code = set(), set()
	for row in doc.get("client_codes") or []:
		row.client_code = check_code(row.client_code)
		if row.company in seen_company:
			frappe.throw(frappe._("{0} has more than one client code").format(row.company))
		if row.client_code in seen_code:
			frappe.throw(frappe._("Client code {0} is used twice").format(row.client_code))
		seen_company.add(row.company)
		seen_code.add(row.client_code)
	before = doc.get_doc_before_save()
	if not before or not frappe.db.table_exists(REQUIREMENT):
		return
	now = {r.company: r.client_code for r in doc.get("client_codes") or []}
	for row in before.get("client_codes") or []:
		if now.get(row.company) != row.client_code and frappe.db.exists(REQUIREMENT, {"company": row.company}):
			frappe.throw(
				frappe._("The client code of {0} is used by requirements and cannot be changed or removed").format(row.company)
			)


def next_requirement_id(client: str, cycle: str) -> tuple[str, int]:
	"""`<CLIENT>-<CYCLE>-R<nnn>` from a monotonic series: a rejected or purged ID is never handed out again."""
	prefix = f"{client}-{cycle}-R"
	seq = getseries(prefix, 3)
	return f"{prefix}{seq}", int(seq)


def next_gap_id(requirement: str) -> str:
	"""`<req_id>-G<n>`; the counter lives on the requirement (row-locked), so a withdrawn element's number is kept."""
	last = frappe.db.get_value(REQUIREMENT, requirement, "last_gap_no", for_update=True) or 0
	frappe.db.set_value(REQUIREMENT, requirement, "last_gap_no", last + 1, update_modified=False)
	return f"{requirement}-G{last + 1}"
