import frappe

from flowlane.intel.graph.cycle_graph import build_cycle_graph
from flowlane.intel.graph.lifecycle import build_lifecycle
from flowlane.intel.nodes import node_id, split


@frappe.whitelist()
def get_cycle_graph(cycle: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	graph = build_cycle_graph(cycle)
	edges = graph["edges"] + graph["code_outside"]
	observed = _observed({split(e["from"])[0] for e in edges}, {split(e["to"])[0] for e in edges})
	for edge in edges:
		edge["observed"] = observed.get((edge["from"], edge["to"]), 0)
	return graph


@frappe.whitelist()
def get_lifecycle(doctype: str) -> dict:
	frappe.has_permission("Intel Cycle", "read", throw=True)
	return build_lifecycle(doctype)


def _observed(from_doctypes: set, to_doctypes: set) -> dict:
	"""(from node, to node) -> Doc Links mining wrote between the graph's DocTypes, per pair and across companies (a link
	mined under a Mapper of the same pair counts too, so it is not proof that a hook ran). Read from the links, not
	Intel Edge Stat: stats count only documents inside a cycle's cases, and a hook-raised document is often in none.

	Counted under both the plain DocType pair and the sub-typed node pair: a cycle that does not split Material
	Request by type still sees links stored with `to_subtype = Purchase`."""
	rows = frappe.get_all(
		"Intel Doc Link",
		filters={"from_doctype": ["in", sorted(from_doctypes) or [""]], "to_doctype": ["in", sorted(to_doctypes) or [""]]},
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
