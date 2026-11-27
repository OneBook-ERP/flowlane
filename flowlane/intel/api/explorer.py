import frappe

from flowlane.intel.graph.cycle_graph import build_cycle_graph
from flowlane.intel.graph.lifecycle import build_lifecycle


@frappe.whitelist()
def get_cycle_graph(cycle: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	return build_cycle_graph(cycle)


@frappe.whitelist()
def get_lifecycle(doctype: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	return build_lifecycle(doctype)
