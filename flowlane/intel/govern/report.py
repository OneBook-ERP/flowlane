"""Read models behind the governance page and the audit export. Snapshot tables only: Cases, Exceptions, Edge/Node Stats."""

import json
import re
from collections import Counter, defaultdict

import frappe
from frappe.utils import add_days, getdate
from pypika.functions import Count

from flowlane.intel.api import pack as pack_api
from flowlane.intel.govern.cases import NEW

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
	"""Not-designed transitions of the pack's live Path exceptions grouped by (from, to): `check_paths` is the single judge of 'not designed'."""
	q, E = _exception_query(pack, "Path", None, False, p_from, p_to)
	groups: Counter = Counter()
	for label, n in q.select(E.transition, Count("*")).groupby(E.transition).run():
		m = TRANSITION.match(label or "")
		if m:
			a, b, _ = m.groups()
			groups[(NEW if a == "(new)" else a, b)] += n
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
	groups = defaultdict(list)
	for r in rows:
		groups[(r.from_doctype, r.to_doctype)].append(r)
	out = []
	for (a, b), g in groups.items():
		count = sum(r.count for r in g)
		timed = [r for r in g if r.median_hours is not None]
		weight = sum(r.count for r in timed)
		out.append(
			{
				"from_doctype": a,
				"to_doctype": b,
				"count": count,
				"median_hours": round(sum(r.median_hours * r.count for r in timed) / weight, 2) if weight else None,
				"p90_hours": max((r.p90_hours or 0 for r in timed), default=None),
			}
		)
	return sorted(out, key=lambda e: -e["count"])


def _nodes(rows) -> list:
	groups = defaultdict(lambda: {"count": 0, "waiting": 0, "rework_count": 0})
	for r in rows:
		g = groups[r["doctype"]]
		g["count"] += r.count
		g["waiting"] += r.waiting
		g["rework_count"] += r.rework_count
	return [{"doctype": d, **g} for d, g in sorted(groups.items())]


# ----------------------------------------------------------------- graph


def governance_graph(snap: dict, edge_stats: list, node_stats: list, path_devs: list | None = None) -> tuple[dict, list]:
	"""Signed snapshot graph (same shape as get_pack's) + mined stats on designed edges + deviation edges from Path exceptions."""
	graph = pack_api.snapshot_graph(snap)
	node_doctype = {n["id"]: _doctype_of(n, snap) for n in graph["nodes"]}
	doctype_node = {}
	for node_id, doctype in node_doctype.items():
		if doctype:
			doctype_node.setdefault(doctype, node_id)
	if NEW in node_doctype:  # the design's Start step stands for documents created from nothing
		node_doctype[NEW] = NEW
		doctype_node[NEW] = NEW
	stats = {(e["from_doctype"], e["to_doctype"]): e for e in edge_stats}
	designed = set()
	for edge in graph["edges"]:
		pair = (node_doctype.get(edge["from"]), node_doctype.get(edge["to"]))
		designed.add(pair)
		stat = stats.get(pair, {})
		edge.update(count=stat.get("count", 0), median_hours=stat.get("median_hours"), usage="used" if stat else "unused")
	deviations = _deviation_edges(graph, path_devs or [], stats, designed, doctype_node, node_doctype)
	node_by_doctype = {n["doctype"]: n for n in node_stats}
	for node in graph["nodes"]:
		node["doctype"] = node_doctype.get(node["id"])
		node["stat"] = node_by_doctype.get(node["doctype"])
	return graph, deviations


def _doctype_of(node: dict, snap: dict) -> str | None:
	step = next((s for s in snap["steps"] if s["step_id"] == node["step"]), None)
	return step["doctype"] if step and step["doctype"] and step["intel_state"] != "Manual" else None


def _deviation_edges(graph, path_devs, stats, designed, doctype_node, node_doctype) -> list:
	out = []
	for dev in path_devs:
		pair = (dev["from_doctype"], dev["to_doctype"])
		if pair in designed or pair[0] == pair[1]:
			continue
		for doctype in pair:
			if doctype not in doctype_node:
				_add_outside_node(graph, doctype, doctype_node, node_doctype)
		median_hours = stats.get(pair, {}).get("median_hours")
		edge = _deviation_edge(len(graph["edges"]), doctype_node[pair[0]], doctype_node[pair[1]], dev["count"], median_hours)
		graph["edges"].append(edge)
		out.append({"from": pair[0], "to": pair[1], "count": dev["count"], "transition": f"{pair[0]} -> {pair[1]}", "median_hours": median_hours})
	return out


def _add_outside_node(graph, doctype, doctype_node, node_doctype) -> None:
	label = "New" if doctype == NEW else doctype
	node = pack_api._node({"step_id": doctype, "name": label, "lane": OUTSIDE, "intel_state": "Deviation"}, doctype, 0)
	node["label"] = label
	graph["nodes"].append(node)
	if OUTSIDE not in graph["lanes"]:
		graph["lanes"].append(OUTSIDE)
	doctype_node[doctype] = node["id"]
	node_doctype[node["id"]] = doctype


def _deviation_edge(index: int, from_id: str, to_id: str, count: int, median_hours) -> dict:
	conn = {"from": from_id, "to": to_id, "variant": None, "kind": "Manual", "intel_state": "Deviation", "label": None}
	edge = pack_api._edge(index, conn, {from_id: from_id, to_id: to_id}, {})
	edge.update(count=count, median_hours=median_hours, usage="deviation")
	return edge


def pack_versions(pack) -> list:
	return frappe.get_all(PACK, filters={"cycle": pack.cycle, "company": pack.company, "status": ["in", ["Signed", "Superseded"]]}, fields=["name", "version", "status", "content_hash", "effective_from"], order_by="effective_from asc, creation asc")


def snapshot_of(pack) -> dict:
	return json.loads(pack.snapshot)
