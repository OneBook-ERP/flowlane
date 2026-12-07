"""Packs signed before the two-step split are stage Full (Plan 11, R72): governance keeps measuring against them."""

import frappe


def execute():
	frappe.reload_doc("flowlane_intel", "doctype", "intel_signed_pack")
	frappe.db.sql("update `tabIntel Signed Pack` set stage = 'Full' where ifnull(stage, '') = ''")
