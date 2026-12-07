"""Load the catalog step codes and code every step of existing Process Intel designs (Plan 11, R68)."""

import frappe


def execute():
	from flowlane.intel.register.stepcodes import assign_design_codes, load_seed

	frappe.reload_doc("flowlane_intel", "doctype", "intel_catalog_step")
	load_seed()
	for map in frappe.get_all("Flowlane Process Map", filters={"intel_role": ["is", "set"]}, pluck="name"):
		assign_design_codes(map)
