import frappe

from flowlane.intel.graph.landscape import build_landscape

READ_ROLES = ["Intel Consultant", "Intel Approver", "Process Analyst", "Lane Manager", "System Manager"]


@frappe.whitelist()
def get_landscape() -> dict:
	frappe.only_for(READ_ROLES)
	return build_landscape()
