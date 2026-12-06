"""Step card of a cycle node (roadmap §4.8)."""

import frappe

from flowlane.intel.stepcard.card import node_card


@frappe.whitelist()
def get_step_card(cycle: str, node: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	if not frappe.db.exists("Intel Cycle", cycle):
		frappe.throw(frappe._("Unknown cycle {0}").format(cycle), frappe.DoesNotExistError)
	return node_card(cycle, node)
