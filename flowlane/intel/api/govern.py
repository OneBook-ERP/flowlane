"""Whitelisted endpoints behind the governance page: headline, graph with mined usage, exception register, documents, audit."""

import re

import frappe
from frappe.utils import cint, now_datetime

from flowlane.intel import nodes, status
from flowlane.intel.api import scope
from flowlane.intel.api.design import READ_ROLES
from flowlane.intel.design.guard import intel_write
from flowlane.intel.govern import audit, report
from flowlane.intel.signoff.stages import GOVERNED_STAGES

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
	if (doc.stage or "Full") not in GOVERNED_STAGES:
		frappe.throw(frappe._("A stage-B pack is not governed: open its stage-A pack"))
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
	packs = frappe.get_all(PACK, filters={"status": "Signed", "stage": ["in", GOVERNED_STAGES], **scope.company_filter()}, fields=["name", "cycle", "company"])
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


def status_documents(pack, from_node: str, to_node: str) -> tuple[list, int]:
	"""((from_name, to_name) rows newest first, total) behind an edge touching a status step (E3), for the pack's
	cycle and company. Documents count for the company their case belongs to (case membership, R48), so a lead and the
	deal converted from it are found whichever owner's company the mined link carries."""
	(from_dt, from_sub), (to_dt, to_sub) = nodes.split(from_node), nodes.split(to_node)
	flows = nodes.NodeIndex(pack.cycle).status_doctypes()  # a plain cross-cycle member (CRM Deal in LEAD) has no statuses here
	if from_dt in flows and from_dt == to_dt and from_sub and to_sub:
		return _logged_moves(pack, status.spec(from_dt), from_sub, to_sub)
	return _status_links(pack, from_node, to_node, flows)


def _logged_moves(pack, row: dict, from_status: str, to_status: str) -> tuple[list, int]:
	"""A status move is a log row from -> to: one query (moves CRM made without a log row are not listed)."""
	doctype = row["doctype"]
	sql = f"""from `tab{row['log_table']}` l join `tabIntel Case` c
		on c.cycle = %(cycle)s and c.company = %(company)s and c.anchor_doctype = %(dt)s and c.anchor_name = l.parent
		where l.parenttype = %(dt)s and l.`{row['from_field']}` = %(a)s and l.`{row['to_field']}` = %(b)s"""
	values = {"cycle": pack.cycle, "company": pack.company, "dt": doctype, "a": from_status, "b": to_status}
	total = frappe.db.sql(f"select count(distinct l.parent) {sql}", values)[0][0]
	names = frappe.db.sql_list(
		f"select l.parent {sql} group by l.parent order by max(l.`{row['to_date_field']}`) desc limit {DOC_LIMIT}", values
	)
	return [(n, n) for n in names], total


def _status_links(pack, from_node: str, to_node: str, flows: set) -> tuple[list, int]:
	"""Links of the pair whose source or target anchors a case of this cycle and company, matched on the statuses
	they joined; status logs are read for those link ends only."""
	from flowlane.intel.govern.cases import CASE

	from_dt, to_dt = nodes.split(from_node)[0], nodes.split(to_node)[0]
	anchors = set(frappe.get_all(CASE, filters={"cycle": pack.cycle, "company": pack.company}, fields=["anchor_doctype", "anchor_name"], as_list=True))
	links = frappe.get_all(
		"Intel Doc Link",
		filters={"from_doctype": from_dt, "to_doctype": to_dt},
		fields=["from_name", "to_name", "to_creation"],
		order_by="to_creation desc",
		limit_page_length=0,
	)
	links = [x for x in links if (from_dt, x.from_name) in anchors or (to_dt, x.to_name) in anchors]
	walks = {dt: status.walks(dt, {x.from_name if dt == from_dt else x.to_name for x in links}) for dt in {from_dt, to_dt} & flows}
	rows = [(x.from_name, x.to_name) for x in links if _link_ends(x, from_dt, to_dt, walks) == (from_node, to_node)]
	return rows[:DOC_LIMIT], len(rows)


def _link_ends(link, from_dt: str, to_dt: str, walks: dict) -> tuple[str, str]:
	target = walks.get(to_dt, {}).get(link.to_name)
	born = target[0].ts if target and target[0].timed else link.to_creation
	source = walks.get(from_dt, {}).get(link.from_name)
	a = nodes.node_id(from_dt, status.at(source, born)) if source else from_dt
	b = nodes.node_id(to_dt, target[0].status) if target else to_dt
	return a, b


def _documents_response(edge_ends: tuple, from_doctype: str, to_doctype: str, found: tuple) -> dict:
	pairs, total = found
	can_open = {d: frappe.has_permission(d, "read") for d in (from_doctype, to_doctype)}
	return {
		"from_doctype": edge_ends[0],
		"to_doctype": edge_ends[1],
		"total": total,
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
