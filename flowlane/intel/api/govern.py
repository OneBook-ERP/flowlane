"""Whitelisted endpoints behind the governance page: headline, graph with mined usage, exception register, documents, audit."""

import re

import frappe
from frappe.utils import cint, now_datetime

from flowlane.intel import nodes
from flowlane.intel.api import scope
from flowlane.intel.api.design import READ_ROLES
from flowlane.intel.design.guard import intel_write
from flowlane.intel.govern import audit, report

PACK, EXC, SETTINGS = report.PACK, report.EXC, "Intel Settings"
NEW = "__new__"
ANALYST_ROLES = ("Process Analyst", "System Manager", "Intel Consultant")
REVIEW_ROLES = ("Process Analyst", "System Manager")
STATUSES = ("Unreviewed", "Justified", "Rejected", "Accepted into design")
PAGE = 50
DOC_LIMIT = 200


def _can_read() -> None:
	frappe.only_for(READ_ROLES + ("Lane Manager",))


def _readable_pack(pack: str):
	doc = frappe.get_doc(PACK, pack)
	doc.check_permission("read")
	scope.check_company(doc.company)
	return doc


def _has(roles) -> bool:
	return bool(set(frappe.get_roles()) & set(roles))


# ----------------------------------------------------------------- masking


def _sees_names() -> bool:
	"""Analysts always see names; everyone else only when the site is not lane-masked, and then only their own lane's."""
	return _has(ANALYST_ROLES) or frappe.db.get_single_value(SETTINGS, "visibility_mode") == "Analyst-all"


def _mask(rows: list) -> list:
	if _sees_names():
		return rows
	me = frappe.session.user
	mine = set(frappe.get_all("Intel User Lane", filters={"user": me}, pluck="lane"))
	for r in rows:
		if r.get("user") and r["user"] != me and r.get("lane") not in mine:
			_hide_user(r)
		if r.get("reviewed_by") and r["reviewed_by"] != me:
			r["reviewed_by"] = None
		if r.get("exception_type") == "Approval":
			_scrub_approvers(r, me)
	return rows


_APPROVER = re.compile(r"[\w.+'-]+@[\w.-]+(?: \(([^)]*)\))?")


def _scrub_approvers(row: dict, me: str) -> None:
	"""Approval exceptions list who set the state ('a@x (Lane), b@y (no lane)'): keep the lanes, drop other people's names."""
	def label(m):
		return m.group(0) if m.group(0).split(" ")[0] == me else (m.group(1) or "a user")

	for field in ("actual", "expected", "transition"):
		if row.get(field):
			row[field] = _APPROVER.sub(label, row[field])


def _hide_user(row: dict) -> None:
	who, label = row["user"], row.get("lane") or "unmapped lane"
	for field in ("transition", "actual", "expected"):
		if row.get(field):
			row[field] = row[field].replace(who, label)
	row["user"] = None
	row["masked"] = True


# ----------------------------------------------------------------- reads


@frappe.whitelist()
def get_governance(pack: str, period_from: str | None = None, period_to: str | None = None) -> dict:
	_can_read()
	doc = _readable_pack(pack)
	edge_stats, node_stats = report.stat_rows(pack, doc.company, period_from, period_to, doc.cycle)
	graph, deviations = report.governance_graph(report.snapshot_of(doc), edge_stats, node_stats, report.path_deviations(pack, period_from, period_to))
	return {
		"pack": {f: doc.get(f) for f in ("name", "process_map", "cycle", "company", "version", "status", "content_hash", "effective_from")},
		"graph": graph,
		"edge_stats": edge_stats,
		"node_stats": node_stats,
		"headline": report.headline(doc, period_from, period_to),
		"deviation_edges": deviations,
		"versions": report.pack_versions(doc),
		"can_review": _has(REVIEW_ROLES),
		"can_export": _has(ANALYST_ROLES),
		"masked": not _sees_names(),
		"last_mined_at": frappe.db.get_single_value(SETTINGS, "last_mined_at"),
	}


@frappe.whitelist()
def list_summaries() -> dict:
	"""{pack: {measured, conforming_pct, exceptions_open}} for every signed pack the user may see: the Home cards."""
	_can_read()
	packs = frappe.get_all(PACK, filters={"status": "Signed", **scope.company_filter()}, fields=["name", "cycle", "company"])
	out = {}
	for p in packs:
		h = report.headline(p, None, None)
		out[p.name] = {k: h[k] for k in ("measured", "conforming_pct", "exceptions_open")}
	return out


@frappe.whitelist()
def list_exceptions(
	pack: str,
	type: str | None = None,
	status: str | None = None,
	include_stale=0,
	period_from: str | None = None,
	period_to: str | None = None,
	page: int = 0,
) -> dict:
	_can_read()
	_readable_pack(pack)
	page = max(cint(page), 0)
	rows, total = report.exception_rows(pack, type or None, status or None, bool(cint(include_stale)), period_from, period_to, page * PAGE, PAGE)
	return {"rows": _mask([dict(r) for r in rows]), "total": total, "page": page, "page_size": PAGE}


@frappe.whitelist(methods=["POST"])
def review_exception(name: str, status: str, justification: str = "") -> dict:
	frappe.only_for(REVIEW_ROLES)
	if status not in STATUSES:
		frappe.throw(frappe._("Unknown status"))
	exc = frappe.get_doc(EXC, name)
	pack = _readable_pack(exc.pack)
	justification = (justification or "").strip()
	if status in ("Justified", "Accepted into design") and not justification:
		frappe.throw(frappe._("A justification is required"))
	exc.status, exc.justification = status, justification or None
	exc.reviewed_by, exc.reviewed_on = (None, None) if status == "Unreviewed" else (frappe.session.user, now_datetime())
	exc.save(ignore_permissions=True)
	if status == "Accepted into design":
		_add_change_request(pack, exc)
	return {"name": exc.name, "status": exc.status}


def _add_change_request(pack, exc) -> None:
	"""The next design version starts from this: a scope item on the map, once per exception."""
	text = f"Change request: {exc.transition or exc.expected} ({exc.ref_doctype} {exc.ref_name}): {exc.justification}"
	if frappe.db.exists("Intel Scope Item", {"process_map": pack.process_map, "text": text}):
		return
	with intel_write():
		frappe.get_doc({"doctype": "Intel Scope Item", "process_map": pack.process_map, "kind": "Assumption", "text": text}).insert(ignore_permissions=True)


@frappe.whitelist()
def get_documents(pack: str, from_doctype: str, to_doctype: str) -> dict:
	"""Document pairs behind an edge, newest first, with Desk links. The ends are graph node ids: a DocType, or
	DocType·sub-type (then only links whose mined sub-type matches)."""
	_can_read()
	doc = _readable_pack(pack)
	if from_doctype == NEW:
		return _new_documents(doc, to_doctype)
	edge_ends = (from_doctype, to_doctype)
	(from_doctype, from_sub), (to_doctype, to_sub) = nodes.split(from_doctype), nodes.split(to_doctype)
	index = nodes.NodeIndex(doc.cycle)
	if {from_doctype, to_doctype} & (index.status_doctypes() | set(nodes.COMPANY_OWNER_FIELDS)):
		return _documents_response(edge_ends, from_doctype, to_doctype, status_documents(doc, *edge_ends))
	filters = {"company": doc.company, "from_doctype": from_doctype, "to_doctype": to_doctype}
	_subtype_filter(filters, "from_subtype", index, from_doctype, from_sub)
	_subtype_filter(filters, "to_subtype", index, to_doctype, to_sub)
	rows = frappe.get_all("Intel Doc Link", filters=filters, fields=["from_name", "to_name"], order_by="creation desc", limit_page_length=DOC_LIMIT)
	total = frappe.db.count("Intel Doc Link", filters)
	can_open = {d: frappe.has_permission(d, "read") for d in (from_doctype, to_doctype)}
	return {
		"from_doctype": edge_ends[0],
		"to_doctype": edge_ends[1],
		"total": total,
		"rows": [{"from_name": r.from_name, "to_name": r.to_name, "from_url": _desk(from_doctype, r.from_name, can_open), "to_url": _desk(to_doctype, r.to_name, can_open)} for r in rows],
	}


def status_documents(pack, from_node: str, to_node: str) -> list[tuple]:
	"""(from_name, to_name) behind an edge touching a status step (E3), newest first: a status move is read from the
	walks, a link is matched on the statuses it joined (Graph.link_nodes); documents of the pack's company only."""
	from flowlane.intel.govern import cases

	graph = cases.Graph(pack.cycle)
	mine = {}
	for doctype in {nodes.split(from_node)[0], nodes.split(to_node)[0]}:
		if doctype in nodes.COMPANY_OWNER_FIELDS:
			mine[doctype] = {r.name for r in cases._doc_rows(doctype, pack.company)}
	ok = lambda d: d[0] not in mine or d[1] in mine[d[0]]  # noqa: E731
	from_dt, to_dt = nodes.split(from_node)[0], nodes.split(to_node)[0]
	if from_dt == to_dt and from_node != to_node and from_dt in graph.walks_doctypes():
		docs = [d for d in graph.walks if d[0] == from_dt and ok(d)]
		rows = [(m[4], m[1], m[1]) for m in graph.moves(docs) if (m[2], m[3]) == (from_node, to_node)]
	else:
		links = frappe.get_all(
			"Intel Doc Link", filters={"from_doctype": from_dt, "to_doctype": to_dt}, fields=["from_name", "to_name", "company", "creation"], limit_page_length=0
		)
		rows = []
		for link in links:
			a, b = (from_dt, link.from_name), (to_dt, link.to_name)
			if ok(a) and ok(b) and link.company == pack.company and graph.link_nodes(a, b) == (from_node, to_node):
				rows.append((graph.born(b), a[1], b[1]))
	rows.sort(key=lambda r: str(r[0] or ""), reverse=True)
	return [(a, b) for _, a, b in rows]


def _documents_response(edge_ends: tuple, from_doctype: str, to_doctype: str, pairs: list) -> dict:
	can_open = {d: frappe.has_permission(d, "read") for d in (from_doctype, to_doctype)}
	return {
		"from_doctype": edge_ends[0],
		"to_doctype": edge_ends[1],
		"total": len(pairs),
		"rows": [
			{"from_name": a, "to_name": b, "from_url": _desk(from_doctype, a, can_open), "to_url": _desk(to_doctype, b, can_open)}
			for a, b in pairs[:DOC_LIMIT]
		],
	}


def _subtype_filter(filters: dict, column: str, index, doctype: str, subtype: str | None) -> None:
	"""A sub-typed node matches its value; the plain (catch-all) node of a sub-typed DocType excludes every listed value."""
	if subtype:
		filters[column] = subtype
		return
	if index.field(doctype):
		listed = [e["subtype"] for e in index.member_nodes() if e["doctype"] == doctype and e["subtype"]]
		filters[column] = ["not in", listed]


def _new_documents(pack, to_node: str) -> dict:
	"""Documents created without an upstream document: the live Path exceptions into `to_node` (DocType or DocType·sub-type).

	The exception label is `(new) -> <node label> (Manual)`, so matching on the exact label keeps a plain catch-all node
	apart from its DocType's sub-typed nodes."""
	to_doctype = nodes.split(to_node)[0]
	into = f"(new) -> {nodes.label(to_node)} (%"
	filters = {"pack": pack.name, "exception_type": "Path", "stale": 0, "ref_doctype": to_doctype, "transition": ["like", into]}
	rows = frappe.get_all(EXC, filters=filters, fields=["ref_name"], order_by="ts desc", limit_page_length=DOC_LIMIT)
	total = frappe.db.count(EXC, filters)
	can_open = {to_doctype: frappe.has_permission(to_doctype, "read")}
	return {
		"from_doctype": NEW,
		"to_doctype": to_node,
		"total": total,
		"rows": [{"from_name": "New", "to_name": r.ref_name, "from_url": None, "to_url": _desk(to_doctype, r.ref_name, can_open)} for r in rows],
	}


def _desk(doctype: str, name: str, can_open: dict) -> str | None:
	if not can_open.get(doctype):
		return None
	return f"/app/{frappe.scrub(doctype).replace('_', '-')}/{frappe.utils.quote(name)}"


# ----------------------------------------------------------------- audit


@frappe.whitelist(methods=["POST"])
def download_audit(pack: str, fmt: str = "pdf", period_from: str | None = None, period_to: str | None = None) -> None:
	"""Streams the audit pack as a file download (never stored)."""
	frappe.only_for(ANALYST_ROLES)
	_readable_pack(pack)
	content, filename = audit.render_audit(pack, period_from, period_to, fmt)
	frappe.local.response.update(filename=filename, filecontent=content, type="download")
