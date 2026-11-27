# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Idempotent setup for the Flowlane Intel module (called from flowlane.setup.ensure_setup)."""

import frappe

INTEL_ROLES = ("Intel Consultant", "Intel Approver", "Process Analyst", "Lane Manager")


def ensure_intel_setup() -> None:
	_ensure_roles()
	from flowlane.intel.catalog.seed import ensure_catalog

	ensure_catalog()


def _ensure_roles() -> None:
	for role in INTEL_ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)
