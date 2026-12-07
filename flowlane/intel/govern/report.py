"""Read models behind the governance page and the audit export. Snapshot tables only: Cases, Exceptions, Edge/Node Stats."""

import json
import re
from collections import Counter, defaultdict

import frappe
from frappe.utils import add_days, getdate
from pypika.functions import Count

from flowlane.intel import nodes
from flowlane.intel.api import pack as pack_api
from flowlane.intel.govern.cases import NEW
from flowlane.intel.signoff.stages import GOVERNED_STAGES

CASE, EXC, EDGE, NODE, PACK = "Intel Case", "Intel Exception", "Intel Edge Stat", "Intel Node Stat", "Intel Signed Pack"
NOT_CHECKED = "approval not checked"
OUTSIDE = "Not in design"
EXC_FIELDS = (
	"name", "exception_type", "transition", "expected", "actual", "ref_doctype", "ref_name", "user", "lane", "ts",
	"status", "justification", "reviewed_by", "reviewed_on", "stale", "case",
)


def _pct(part, whole) -> float | None:
	return round(100 * (part or 0) / whole, 1) if whole else None


def _end(day) -> str:
	return f"{add_days(getdate(day), 1)} 00:00:00"


def _period(q, table, column, p_from, p_to):
	if p_from:
		q = q.where(column >= f"{getdate(p_from)} 00:00:00")
	if p_to:
		q = q.where(column < _end(p_to))
	return q


def headline(pack, p_from=None, p_to=None) -> dict:
	"""`pack` is a pack doc or any object with name, company and cycle. Cases of the pack's company+cycle in the period: measured against this pack, plus unmeasured."""
	C = frappe.qb.DocType(CASE)
	base = frappe.qb.from_(C).where(C.company == pack.company).where(C.cycle == pack.cycle)
	mine = _period(base.where(C.pack == pack.name), C, C.first_ts, p_from, p_to)
	row = mine.select(
		Count("*").as_("measured"),
		Count(frappe.qb.terms.Case().when(C.conforms == 1, 1)).as_("conforming"),
		Count(frappe.qb.terms.Case().when(C.path_ok == 1, 1)).as_("path"),
		Count(frappe.qb.terms.Case().when(C.roles_ok == 1, 1)).as_("role"),
		Count(frappe.qb.terms.Case().when(C.approvals_ok == 1, 1)).as_("approval"),
		Count(frappe.qb.terms.Case().when(C.notes.like(f"%{NOT_CHECKED}%"), 1)).as_("unchecked"),
	).run(as_dict=True)[0]
	unmeasured = _period(base.where(C.status == "Unmeasured"), C, C.first_ts, p_from, p_to).select(Count("*")).run()[0][0]
	measured = row.measured
	return {
		"cases": measured + unmeasured,
		"measured": measured,
		"unmeasured": unmeasured,
		"conforming_pct": _pct(row.conforming, measured),
		"path_pct": _pct(row.path, measured),
		"role_pct": _pct(row.role, measured),
		"approval_pct": _pct(row.approval, measured),
		"approval_unchecked": row.unchecked,
		"exceptions_open": count_exceptions(pack.name, "Unreviewed", p_from, p_to),
	}


def _exception_query(pack, type_=None, status=None, include_stale=False, p_from=None, p_to=None):
	E, C = frappe.qb.DocType(EXC), frappe.qb.DocType(CASE)
	q = frappe.qb.from_(E).left_join(C).on(C.name == E.case).where(E.pack == pack)
	if not include_stale:
		q = q.where(E.stale == 0)
	if type_:
		q = q.where(E.exception_type == type_)
	if status:
		q = q.where(E.status == status)
	return _period(q, C, C.first_ts, p_from, p_to), E


def count_exceptions(pack, status=None, p_from=None, p_to=None, **kw) -> int:
	q, _ = _exception_query(pack, status=status, p_from=p_from, p_to=p_to, **kw)
	return q.select(Count("*")).run()[0][0]


def exception_rows(pack, type_=None, status=None, include_stale=False, p_from=None, p_to=None, start=0, limit=50) -> tuple[list, int]:
	q, E = _exception_query(pack, type_, status, include_stale, p_from, p_to)
	total = q.select(Count("*")).run()[0][0]
	rows = q.select(*(getattr(E, f) for f in EXC_FIELDS)).orderby(E.ts, order=frappe.qb.desc).orderby(E.name).limit(limit).offset(start).run(as_dict=True)
	return rows, total


TRANSITION = re.compile(r"^(.+?) -> (.+?) \(([^)]+)\)$")


def path_deviations(pack, p_from=None, p_to=None) -> list:
	"""Not-designed transitions of the pack's live Path exceptions grouped by (from node, to node): `check_paths` is the single
	judge of 'not designed'. `from_doctype` / `to_doctype` hold node ids (the DocType, or DocType·sub-type)."""
	q, E = _exception_query(pack, "Path", None, False, p_from, p_to)
	groups: Counter = Counter()
	for label, n in q.select(E.transition, Count("*")).groupby(E.transition).run():
		m = TRANSITION.match(label or "")
		if m:
			a, b, _ = m.groups()
			groups[(NEW if a == "(new)" else nodes.from_label(a), nodes.from_label(b))] += n
	return [{"from_doctype": a, "to_doctype": b, "count": n} for (a, b), n in sorted(groups.items())]


def stat_rows(pack: str, company: str, p_from=None, p_to=None, cycle: str | None = None) -> tuple[list, list]:
	"""(edge_stats, node_stats) summed over the months of the period; the median is the count-weighted mean of monthly medians."""
	months = {}
	if p_from:
		months["from"] = str(getdate(p_from))[:7]
	if p_to:
		months["to"] = str(getdate(p_to))[:7]
	filters = {"pack": pack, "company": company}
	if cycle:
		filters["cycle"] = cycle
	return _edges(_filtered(EDGE, filters, months)), _nodes(_filtered(NODE, filters, months))


def _filtered(doctype, filters, months):
	filters = dict(filters)
	if months.get("from") and months.get("to"):
		filters["period"] = ["between", [months["from"], months["to"]]]
	elif months.get("from"):
		filters["period"] = [">=", months["from"]]
	elif months.get("to"):
		filters["period"] = ["<=", months["to"]]
	return frappe.get_all(doctype, filters=filters, fields=["*"], limit_page_length=0)


def _edges(rows) -> list:
	"""Summed per (from node, to node); sub-type keys appear only on sub-typed ends."""
	groups = defaultdict(list)
	for r in rows:
		groups[(nodes.node_id(r.from_doctype, r.get("from_subtype")), nodes.node_id(r.to_doctype, r.get("to_subtype")))].append(r)
	out = []
	for (a, b), g in groups.items():
		count = sum(r.count for r in g)
		timed = [r for r in g if r.median_hours is not None]
		weight = sum(r.count for r in timed)
		out.append(
			{
				**_ends(a, b),
				"count": count,
				"median_hours": round(sum(r.median_hours * r.count for r in timed) / weight, 2) if weight else None,
				"p90_hours": max((r.p90_hours or 0 for r in timed), default=None),
			}
		)
	return sorted(out, key=lambda e: -e["count"])


def _ends(a: str, b: str) -> dict:
	(from_dt, from_sub), (to_dt, to_sub) = nodes.split(a), nodes.split(b)
	out = {"from_doctype": from_dt, "to_doctype": to_dt}
	if from_sub or to_sub:
		out.update(from_subtype=from_sub, to_subtype=to_sub, **{"from": a, "to": b})
	return out


def edge_node(stat: dict) -> tuple[str, str]:
	"""(from node, to node) of an edge stat row."""
	return stat.get("from") or stat["from_doctype"], stat.get("to") or stat["to_doctype"]


def _nodes(rows) -> list:
	groups = defaultdict(lambda: {"count": 0, "waiting": 0, "rework_count": 0})
	for r in rows:
		g = groups[nodes.node_id(r["doctype"], r.get("subtype"))]
		g["count"] += r.count
		g["waiting"] += r.waiting
		g["rework_count"] += r.rework_count
	return [_node_stat(node, g) for node, g in sorted(groups.items())]


def _node_stat(node: str, g: dict) -> dict:
	doctype, subtype = nodes.split(node)
	return {"doctype": doctype, **({"subtype": subtype, "node": node} if subtype else {}), **g}


# ----------------------------------------------------------------- graph


def governance_graph(snap: dict, edge_stats: list, node_stats: list, path_devs: list | None = None) -> tuple[dict, list]:
	"""Signed snapshot graph (same shape as get_pack's) + mined stats on designed edges + deviation edges from Path exceptions.

	Everything is matched by design node (DocType, or DocType·sub-type): `key_of` maps a graph node id to its design node,
	`graph_node` the other way (first graph node per design node). A graph node's `doctype` holds its design node.
	"""
	graph = pack_api.snapshot_graph(snap)
	key_of = {n["id"]: _design_node(n, snap) for n in graph["nodes"]}
	graph_node = {}
	for node_id, key in key_of.items():
		if key:
			graph_node.setdefault(key, node_id)
	if NEW in key_of:  # the design's Start step stands for documents created from nothing
		key_of[NEW] = NEW
		graph_node[NEW] = NEW
	stats = {edge_node(e): e for e in edge_stats}
	designed = set()
	for edge in graph["edges"]:
		pair = (key_of.get(edge["from"]), key_of.get(edge["to"]))
		designed.add(pair)
		stat = stats.get(pair, {})
		edge.update(count=stat.get("count", 0), median_hours=stat.get("median_hours"), usage="used" if stat else "unused")
	deviations = _deviation_edges(graph, path_devs or [], stats, designed, graph_node, key_of)
	stat_by_node = {n.get("node") or n["doctype"]: n for n in node_stats}
	for node in graph["nodes"]:
		node["doctype"] = key_of.get(node["id"])
		node["stat"] = stat_by_node.get(node["doctype"])
	return graph, deviations


def _design_node(node: dict, snap: dict) -> str | None:
	"""The design node a graph node stands for (DocType, or DocType·sub-type); None for manual steps."""
	step = next((s for s in snap["steps"] if s["step_id"] == node["step"]), None)
	if not (step and step["doctype"] and step["intel_state"] != "Manual"):
		return None
	return nodes.node_id(step["doctype"], step.get("subtype"))


def _deviation_edges(graph, path_devs, stats, designed, graph_node, key_of) -> list:
	out = []
	for dev in path_devs:
		pair = (dev["from_doctype"], dev["to_doctype"])
		if pair in designed or pair[0] == pair[1]:
			continue
		for key in pair:
			if key not in graph_node:
				_add_outside_node(graph, key, graph_node, key_of)
		median_hours = stats.get(pair, {}).get("median_hours")
		edge = _deviation_edge(len(graph["edges"]), graph_node[pair[0]], graph_node[pair[1]], dev["count"], median_hours)
		graph["edges"].append(edge)
		transition = f"{nodes.label(pair[0])} -> {nodes.label(pair[1])}"
		out.append({"from": pair[0], "to": pair[1], "count": dev["count"], "transition": transition, "median_hours": median_hours})
	return out


def _add_outside_node(graph, key, graph_node, key_of) -> None:
	label = "New" if key == NEW else nodes.label(key)
	node = pack_api._node({"step_id": key, "name": label, "lane": OUTSIDE, "intel_state": "Deviation"}, key, 0)
	node["label"] = label
	graph["nodes"].append(node)
	if OUTSIDE not in graph["lanes"]:
		graph["lanes"].append(OUTSIDE)
	graph_node[key] = node["id"]
	key_of[node["id"]] = key


def _deviation_edge(index: int, from_id: str, to_id: str, count: int, median_hours) -> dict:
	conn = {"from": from_id, "to": to_id, "variant": None, "kind": "Manual", "intel_state": "Deviation", "label": None}
	edge = pack_api._edge(index, conn, {from_id: from_id, to_id: to_id}, {})
	edge.update(count=count, median_hours=median_hours, usage="deviation")
	return edge


def pack_versions(pack) -> list:
	return frappe.get_all(PACK, filters={"cycle": pack.cycle, "company": pack.company, "status": ["in", ["Signed", "Superseded"]], "stage": ["in", GOVERNED_STAGES]}, fields=["name", "version", "status", "content_hash", "effective_from"], order_by="effective_from asc, creation asc")


def snapshot_of(pack) -> dict:
	return json.loads(pack.snapshot)
