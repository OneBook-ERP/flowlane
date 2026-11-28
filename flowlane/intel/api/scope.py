"""Company scoping shared by the Intel API modules."""

import frappe
from frappe.permissions import filter_allowed_docs_for_doctype, get_user_permissions

PACK = "Intel Signed Pack"


def allowed_companies(user: str | None = None, doctype: str = PACK) -> list[str] | None:
	"""Companies the user is restricted to, or None when no Company User Permission applies to `doctype`.

	The pack's company is a Data field, so Frappe does not apply Company User Permissions to it by itself. A permission
	limited to other doctypes (applicable_for) says nothing about Intel data and must not lock the user out.
	"""
	perms = get_user_permissions(user or frappe.session.user).get("Company")
	if not perms:
		return None
	allowed, _ = filter_allowed_docs_for_doctype(perms, doctype)
	return allowed or None


def company_filter(user: str | None = None) -> dict:
	allowed = allowed_companies(user)
	return {} if allowed is None else {"company": ["in", allowed]}


def check_company(company: str | None) -> None:
	allowed = allowed_companies()
	if allowed is not None and company not in allowed:
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
