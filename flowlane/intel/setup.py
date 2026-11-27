# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Idempotent setup for the Flowlane Intel module (called from flowlane.setup.ensure_setup)."""

import frappe

INTEL_ROLES = ("Intel Consultant", "Intel Approver", "Process Analyst", "Lane Manager")


def ensure_intel_setup() -> None:
	_ensure_roles()
	from flowlane.intel.catalog.seed import ensure_catalog

	ensure_catalog()
	_enqueue_extraction()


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
