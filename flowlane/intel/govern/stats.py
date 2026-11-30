"""Edge and node statistics per (pack in force, company, month). Fully recomputed per (cycle, company): delete + insert."""

from collections import defaultdict
from statistics import median

import frappe
from frappe.utils import add_days, now_datetime

from flowlane.intel import nodes, status
from flowlane.intel.govern.cases import CASE, Graph, pack_in_force

EDGE, NODE = "Intel Edge Stat", "Intel Node Stat"
WAITING_DAYS = 3


def compute_stats(cycle: str, company: str | None = None, exact_only: bool = False, graph=None) -> dict:
	"""Edge: count + median/p90 hours from upstream Submitted (fallback Created) to downstream Created.
	Node: documents created in the month, waiting (submitted, no outbound link, older than 3 days; only doctypes that
	have outbound links at all) and rework (Amended events). Period/pack come from the document's creation event.
	Rows are per node: a sub-typed document (Stock Entry·Manufacture) counts under its sub-type (`subtype` columns)."""
	graph = graph or Graph(cycle)
	members = sorted(graph.membership.index.doctypes)
	companies = [company] if company else sorted({c for c in frappe.get_all("Company", pluck="name")})
	events = _events(members, exact_only)
	out = {"edges": 0, "nodes": 0}
	for comp in companies:
		_clear(cycle, comp)
		docs = _case_docs(graph, cycle, comp)
		graph.load_walks(docs)
		out["edges"] += _edges(cycle, comp, members, events, docs, graph)
		out["nodes"] += _nodes(cycle, comp, members, events, docs, graph)
	return out


def _clear(cycle: str, company: str) -> None:
	frappe.db.delete(EDGE, {"company": company, "cycle": cycle})
	frappe.db.delete(NODE, {"company": company, "cycle": cycle})


def _case_docs(graph: Graph, cycle: str, company: str) -> set:
	"""Documents belonging to the cycle: the members of its cases (a Sales Order of an O2C case is not a P2P document)."""
	anchors = frappe.get_all(CASE, filters={"cycle": cycle, "company": company}, fields=["anchor_doctype", "anchor_name"], limit_page_length=0)
	docs: set = set()
	for a in anchors:
		docs.update(graph.component((a.anchor_doctype, a.anchor_name)))
	return docs


def _events(members: list, exact_only: bool) -> dict:
	"""{(doctype, name): {event: earliest ts}}"""
	filters = {"ref_doctype": ["in", members], "event": ["in", ["Created", "Amended", "Submitted"]]}
	if exact_only:
		filters["ts_quality"] = "Exact"
	out: dict = defaultdict(dict)
	rows = frappe.get_all("Intel Event", filters=filters, fields=["ref_doctype", "ref_name", "event", "ts"], limit_page_length=0)
	for r in rows:
		cur = out[(r.ref_doctype, r.ref_name)]
		if r.event not in cur or r.ts < cur[r.event]:
			cur[r.event] = r.ts
	return out


def _created(ev: dict):
	return ev.get("Created") or ev.get("Amended")


def _period(ts) -> str:
	return ts.strftime("%Y-%m")


def _edges(cycle: str, company: str, members: list, events: dict, docs: set, graph) -> int:
	links = frappe.get_all(
		"Intel Doc Link",
		filters={"company": company, "from_doctype": ["in", members], "to_doctype": ["in", members]},
		fields=["from_doctype", "from_name", "to_doctype", "to_name"],
		limit_page_length=0,
	)
	links += _owner_company_links(members, company)
	groups: dict = defaultdict(list)
	for link in links:
		if (link.from_doctype, link.from_name) not in docs or (link.to_doctype, link.to_name) not in docs:
			continue
		down = _created(events.get((link.to_doctype, link.to_name), {}))
		if not down:
			continue
		up = events.get((link.from_doctype, link.from_name), {})
		start = up.get("Submitted") or _created(up)
		hours = max((down - start).total_seconds() / 3600, 0) if start else None
		pack = pack_in_force(cycle, company, down)
		a, b = graph.link_nodes((link.from_doctype, link.from_name), (link.to_doctype, link.to_name))
		groups[(pack, _period(down), a, b)].append(hours)
	_status_edges(cycle, company, docs, graph, groups)
	for (pack, period, a, b), hours in groups.items():
		known = sorted(h for h in hours if h is not None)
		(from_dt, from_sub), (to_dt, to_sub) = nodes.split(a), nodes.split(b)
		frappe.get_doc(
			{
				"doctype": EDGE,
				"pack": pack,
				"cycle": cycle,
				"company": company,
				"period": period,
				"from_doctype": from_dt,
				"from_subtype": from_sub,
				"to_doctype": to_dt,
				"to_subtype": to_sub,
				"count": len(hours),
				"median_hours": round(median(known), 2) if known else None,
				"p90_hours": round(_percentile(known, 0.9), 2) if known else None,
			}
		).insert(ignore_permissions=True)
	return len(groups)


def _owner_company_links(members: list, company: str) -> list:
	"""Links into a DocType without a company field (CRM Deal) carry the target owner's company, which can differ from
	the case's (an SDR's lead converted into an AE's deal): they count where the case is, by membership (`docs`)."""
	targets = [d for d in members if d in nodes.COMPANY_OWNER_FIELDS and not frappe.get_meta(d).has_field("company")]
	if not targets:
		return []
	return frappe.get_all(
		"Intel Doc Link",
		filters={"company": ["!=", company], "from_doctype": ["in", members], "to_doctype": ["in", targets]},
		fields=["from_doctype", "from_name", "to_doctype", "to_name"],
		limit_page_length=0,
	)


def _status_edges(cycle: str, company: str, docs: set, graph, groups: dict) -> None:
	"""A status move's stat is the time spent in the from-status (E3), in the month of the move. A move into an unlogged
	visit has no trusted time and is left out; one out of an untrusted visit counts without hours."""
	for doc in sorted(d for d in docs if d in graph.walks):
		for prev, nxt in status.moves(graph.walks[doc]):
			if not (nxt.ts and nxt.timed):
				continue
			hours = max((nxt.ts - prev.ts).total_seconds() / 3600, 0) if prev.ts and prev.timed else None
			ends = (nodes.node_id(doc[0], prev.status), nodes.node_id(doc[0], nxt.status))
			groups[(pack_in_force(cycle, company, nxt.ts), _period(nxt.ts), *ends)].append(hours)


def _percentile(values: list, q: float) -> float:
	pos = (len(values) - 1) * q
	low = int(pos)
	high = min(low + 1, len(values) - 1)
	return values[low] + (values[high] - values[low]) * (pos - low)


def _nodes(cycle: str, company: str, members: list, events: dict, docs: set, graph) -> int:
	node_of = graph.node
	in_cycle = {"company": company, "to_doctype": ["in", list(members) or [""]]}  # only hand-offs inside this cycle count
	# "waiting" is gated DocType-level: a node counts waiting only if its DocType has any outbound hand-off in the cycle,
	# so a sub-typed node (Stock Entry·Manufacture) inherits its DocType's outbound links (e.g. from Stock Entry·Transfer)
	has_outbound = set(frappe.get_all("Intel Doc Link", filters=in_cycle, pluck="from_doctype"))
	linked_from = set(frappe.db.get_all("Intel Doc Link", filters=in_cycle, fields=["from_doctype", "from_name"], as_list=True))
	cutoff = add_days(now_datetime(), -WAITING_DAYS)
	groups: dict = defaultdict(lambda: {"count": 0, "waiting": 0, "rework": 0})
	for doctype in members:
		names = _case_doc_status(doctype, docs)
		if not names:
			continue
		for name, docstatus in names.items():
			if (doctype, name) in graph.walks:
				_count_visits(cycle, company, graph.walks[(doctype, name)], doctype, groups)
				continue
			ev = events.get((doctype, name), {})
			created = _created(ev)
			if not created:
				continue
			g = groups[(pack_in_force(cycle, company, created), _period(created), node_of((doctype, name)))]
			g["count"] += 1
			g["rework"] += "Amended" in ev and 1 or 0
			submitted = ev.get("Submitted")
			if docstatus == 1 and submitted and submitted < cutoff and doctype in has_outbound and (doctype, name) not in linked_from:
				g["waiting"] += 1
	# the Node Stat field is literally named "doctype", which collides with Document.doctype: insert rows directly
	now = now_datetime()
	cols = ["name", "creation", "modified", "modified_by", "owner", "pack", "cycle", "company", "period", "doctype", "subtype", "count", "waiting", "rework_count"]
	rows = [
		[frappe.generate_hash(length=10), now, now, "Administrator", "Administrator", pack, cycle, company, period, *nodes.split(node), g["count"], g["waiting"], g["rework"]]
		for (pack, period, node), g in groups.items()
	]
	if rows:
		frappe.db.bulk_insert(NODE, cols, rows)
	return len(groups)


def _count_visits(cycle: str, company: str, visits: list, doctype: str, groups) -> None:
	"""A status-flow document counts once per status it entered, in the month it entered it (E3)."""
	for visit in visits:
		if visit.ts and visit.timed:
			groups[(pack_in_force(cycle, company, visit.ts), _period(visit.ts), nodes.node_id(doctype, visit.status))]["count"] += 1


def _case_doc_status(doctype: str, docs: set) -> dict:
	names = [n for d, n in docs if d == doctype]
	out: dict = {}
	for i in range(0, len(names), 1000):
		rows = frappe.get_all(doctype, filters={"name": ["in", names[i : i + 1000]]}, fields=["name", "docstatus"], limit_page_length=0)
		out.update({r.name: r.docstatus for r in rows})
	return out
