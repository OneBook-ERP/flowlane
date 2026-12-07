"""Each legacy gap's acceptance text becomes a Draft Gherkin gap test (Plan 12 Task 1); the text itself is kept."""

import frappe


def execute():
	from flowlane.intel.acceptance.tests import migrate_legacy_acceptance

	for doctype in ("intel_requirement", "intel_acceptance_test"):
		frappe.reload_doc("flowlane_intel", "doctype", doctype)
	print(f"Intel legacy acceptance tests: {migrate_legacy_acceptance()} created")
