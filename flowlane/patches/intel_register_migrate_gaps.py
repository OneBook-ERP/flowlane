"""Every Intel Gap row becomes a requirement and its gap element, flagged legacy (Plan 11, R69, R70)."""

import frappe


def execute():
	from flowlane.intel.register.migrate import migrate_gaps

	for doctype in ("intel_requirement", "intel_gap", "intel_settings", "intel_client_code"):
		frappe.reload_doc("flowlane_intel", "doctype", doctype)
	result = migrate_gaps()
	print(f"Intel register migration: {result}")
