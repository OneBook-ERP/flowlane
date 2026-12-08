"""Designs made before Plan 13 record the catalog they were built against, once (I3): the committed catalog version when
it matches the site's ERPNext major, else `none:<major>`. Runs once as a patch, never on every migrate, so a design
signed with an empty version is never stamped later (its stage A keeps rebuilding)."""

import frappe


def execute():
	from flowlane.intel.catalog.onebook import current_version

	frappe.reload_doc("flowlane", "doctype", "flowlane_process_map")
	version = current_version()
	for name in frappe.get_all("Flowlane Process Map", filters={"intel_role": ["is", "set"], "intel_catalog_version": ["is", "not set"]}, pluck="name"):
		frappe.db.set_value("Flowlane Process Map", name, "intel_catalog_version", version, update_modified=False)
