"""Edge/Node Stats gained a `cycle`; rows without one predate it and are derived data: delete them (the next mining run recomputes)."""

import frappe


def execute():
	for doctype in ("Intel Edge Stat", "Intel Node Stat"):
		frappe.db.delete(doctype, {"cycle": ["is", "not set"]})
