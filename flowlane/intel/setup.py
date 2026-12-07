# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Idempotent setup for the Flowlane Intel module (called from flowlane.setup.ensure_setup)."""

import frappe

INTEL_ROLES = ("Intel Consultant", "Intel Approver", "Process Analyst", "Lane Manager", "Intel Senior Consultant")


def ensure_intel_setup() -> None:
	_ensure_roles()
	if not _has_erpnext():
		# the catalogue links to ERPNext DocTypes; nothing to seed or extract without it
		return
	from flowlane.intel.catalog.seed import ensure_catalog

	try:
		ensure_catalog()
	except Exception:
		frappe.log_error(title="Intel catalogue seeding failed")
		return
	_enqueue_extraction()


def _has_erpnext() -> bool:
	return "erpnext" in frappe.get_installed_apps()


def _ensure_roles() -> None:
	for role in INTEL_ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def _enqueue_extraction() -> None:
	"""Refresh transitions after every migrate; skipped in tests (the tests run it themselves)."""
	if frappe.flags.in_test:
		return
	try:
		frappe.enqueue(
			"flowlane.intel.extract.runner.run_extraction",
			queue="long",
			enqueue_after_commit=True,
			job_id="flowlane_intel_extract",
			deduplicate=True,
		)
	except Exception:
		frappe.log_error("Could not enqueue Intel extraction")
