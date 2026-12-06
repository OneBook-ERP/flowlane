"""Step card of a cycle node (roadmap §4.8)."""

import frappe

from flowlane.intel import nodes
from flowlane.intel.nodes import NodeIndex
from flowlane.intel.signoff.pack import CONSULTANT_ROLES
from flowlane.intel.stepcard.card import node_card, redact


@frappe.whitelist()
def get_step_card(cycle: str, node: str) -> dict:
	"""The node's card. The node's DocType must be a member of the cycle and readable by the caller; only consultants
	get site-code conditions, notification and assignment details in full, everyone else a redacted card (R63a)."""
	if not frappe.db.exists("Intel Cycle", cycle):
		frappe.throw(frappe._("Unknown cycle {0}").format(cycle), frappe.DoesNotExistError)
	frappe.has_permission("Intel Cycle", "read", doc=cycle, throw=True)
	doctype = nodes.split(node)[0]
	if doctype not in NodeIndex(cycle).doctypes:
		frappe.throw(frappe._("{0} is not a step of cycle {1}").format(doctype, cycle), frappe.PermissionError)
	frappe.has_permission(doctype, "read", throw=True)
	card = node_card(cycle, node)
	return card if set(frappe.get_roles()) & set(CONSULTANT_ROLES) else redact(card)
