import frappe

from flowlane.intel.graph.cycle_graph import build_cycle_graph
from flowlane.intel.graph.lifecycle import build_lifecycle
from flowlane.intel.nodes import node_id


@frappe.whitelist()
def get_cycle_graph(cycle: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	graph = build_cycle_graph(cycle)
	observed = _observed()
	for edge in graph["edges"] + graph["code_outside"]:
		edge["observed"] = observed.get((edge["from"], edge["to"]), 0)
	return graph


@frappe.whitelist()
def get_lifecycle(doctype: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	return build_lifecycle(doctype)


def _observed() -> dict:
	"""(from node, to node) -> Doc Links mining wrote between them. Read from the links, not Intel Edge Stat: stats
	count only documents inside a cycle's cases, and a document a hook raises often belongs to no case yet.

	Counted under both the plain DocType pair and the sub-typed node pair: a cycle that does not split Material
	Request by type still sees links stored with `to_subtype = Purchase`."""
	rows = frappe.get_all(
		"Intel Doc Link",
		fields=["from_doctype", "from_subtype", "to_doctype", "to_subtype", {"COUNT": "*", "as": "n"}],
		group_by="from_doctype, from_subtype, to_doctype, to_subtype",
		limit_page_length=0,
	)
	out: dict = {}
	for r in rows:
		keys = {(r.from_doctype, r.to_doctype), (node_id(r.from_doctype, r.from_subtype), node_id(r.to_doctype, r.to_subtype))}
		for key in keys:
			out[key] = out.get(key, 0) + r.n
	return out
