"""Setting choices are one per company and setting field, shared by every cycle (I1). Rows made per design before that
get their company, and rows that agree in value, reason and frozen recommendation are folded into one (nothing any
design signs changes). Rows that disagree stay: the designs show the conflict and stage A is blocked until a consultant
keeps one."""

import frappe


def execute():
	from flowlane.intel.catalog import settings

	frappe.reload_doc("flowlane_intel", "doctype", "intel_setting_choice")
	frappe.db.sql(
		"""update `tabIntel Setting Choice` c join `tabFlowlane Process Map` m on m.name = c.process_map
		set c.company = m.intel_company where ifnull(c.company, '') = ''"""
	)
	settings.merge_identical()
