import frappe

from flowlane.intel.graph.cycle_graph import build_cycle_graph
from flowlane.intel.graph.lifecycle import build_lifecycle
from flowlane.intel.nodes import node_id


@frappe.whitelist()
def get_cycle_graph(cycle: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	graph = build_cycle_graph(cycle)
	observed = _observed(cycle)
	for edge in graph["edges"]:
		edge["observed"] = observed.get((edge["from"], edge["to"]), 0)
	return graph


@frappe.whitelist()
def get_lifecycle(doctype: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	return build_lifecycle(doctype)


def _observed(cycle: str) -> dict:
	"""(from node, to node) -> hand-offs mining counted in this cycle's cases (all companies and months)."""
	rows = frappe.get_all(
		"Intel Edge Stat",
		filters={"cycle": cycle},
		fields=["from_doctype", "from_subtype", "to_doctype", "to_subtype", "count"],
		limit_page_length=0,
	)
	out: dict = {}
	for r in rows:
		key = (node_id(r.from_doctype, r.from_subtype), node_id(r.to_doctype, r.to_subtype))
		out[key] = out.get(key, 0) + (r.count or 0)
	return out
