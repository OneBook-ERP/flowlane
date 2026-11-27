"""Case builder: one Intel Case per anchor document (plus orphan member documents), measured against the pack in force.

A case is the set of cycle-member documents reachable from its anchor over Intel Doc Links (both directions). See Graph.component for the walk boundaries. Cases are keyed by (cycle, anchor_doctype, anchor_name); re-runs update in place.
"""

from dataclasses import dataclass, field

import frappe

from flowlane.intel.govern.keys import fingerprint

NEW = "__new__"
CASE = "Intel Case"
PACK = "Intel Signed Pack"
IN_FORCE = ("Signed", "Superseded")
REWORK_KINDS = ("Return", "Amend")


@dataclass
class CaseCtx:
	"""In-memory view of one case: what the checks need, independent of how it was built."""

	name: str | None
	company: str | None
	anchor_doctype: str
	anchor_name: str
	docs: list = field(default_factory=list)  # [(doctype, name)]
	used: list = field(default_factory=list)  # [(from_doctype, to_doctype, kind, from_name, to_name)]; from_doctype == NEW for entries
	pack: str | None = None
	notes: list = field(default_factory=list)
	anchored: object = None  # anchor creation timestamp: selects the pack in force


class Graph:
	"""Doc Links of a cycle's member doctypes, loaded once (links table only, never transactions)."""

	def __init__(self, cycle: str):
		self.cycle = cycle
		self.anchor_doctype = frappe.db.get_value("Intel Cycle", cycle, "anchor_doctype")
		self.members = set(frappe.get_all("Intel Cycle Member", filters={"parent": cycle}, pluck="member_doctype"))
		self.members.add(self.anchor_doctype)
		self.kinds = dict(frappe.get_all("Intel Transition", fields=["name", "kind"], as_list=True))
		self.out: dict = {}
		self.inbound: set = set()
		self.cancelled = self._cancelled()
		self._load()

	def _load(self):
		rows = frappe.get_all(
			"Intel Doc Link",
			filters={"from_doctype": ["in", list(self.members)], "to_doctype": ["in", list(self.members)]},
			fields=["from_doctype", "from_name", "to_doctype", "to_name", "transition"],
			limit_page_length=0,
		)
		self.adj: dict = {}
		self.back: dict = {}
		self.back_rework: dict = {}
		for r in rows:
			a, b = (r.from_doctype, r.from_name), (r.to_doctype, r.to_name)
			kind = self.kinds.get(r.transition)
			self.out.setdefault(a, []).append((b, kind))
			self.back.setdefault(b, []).append(a)
			self.adj.setdefault(a, set()).add(b)
			self.adj.setdefault(b, set()).add(a)
			if kind in REWORK_KINDS:
				self.back_rework.setdefault(b, []).append(a)
			if kind not in REWORK_KINDS:  # a document amended from / returning another one was still born somewhere else
				self.inbound.add(b)

	def _cancelled(self) -> set:
		"""Cancelled documents: the miner skips their links, so a missing inbound link proves nothing about them."""
		out = set()
		for doctype in self.members:
			out.update((doctype, n) for n in frappe.get_all(doctype, filters={"docstatus": 2}, pluck="name", limit_page_length=0))
		return out

	def _enterable(self, node: tuple, start: tuple) -> bool:
		return node[0] != self.anchor_doctype or node == start

	def component(self, start: tuple) -> list:
		"""The start document, its ancestors (sources, transitively) and its descendants (targets, transitively).

		Amend/Return links are followed back to the original (a cancelled original still belongs to its case).
		Ancestors are never expanded downstream and descendants never upstream, so a shared document (one payment
		for two invoices, one MR feeding two POs) does not pull another chain into the case; other anchor-type
		documents are never entered.
		"""
		seen = {start}
		forward = lambda n: [t for t, _ in self.out.get(n, ())] + self.back_rework.get(n, [])  # noqa: E731  (+ the original of an amendment/return)
		for step in (lambda n: self.back.get(n, ()), forward):
			queue = [start]
			while queue:
				node = queue.pop()
				for nxt in step(node):
					if nxt not in seen and self._enterable(nxt, start):
						seen.add(nxt)
						queue.append(nxt)
		return sorted(seen)

	def touches_anchor(self, start: tuple) -> bool:
		"""Undirected: is any anchor-type document connected to `start`?"""
		seen, queue = {start}, [start]
		while queue:
			node = queue.pop()
			if node[0] == self.anchor_doctype:
				return True
			for nxt in self.adj.get(node, ()):
				if nxt not in seen:
					seen.add(nxt)
					queue.append(nxt)
		return False

	def used(self, docs: list) -> list:
		inside = set(docs)
		used = [(a[0], b[0], kind, a[1], b[1]) for a in docs for (b, kind) in self.out.get(a, ()) if b in inside]
		used += [(NEW, d[0], "Manual", "", d[1]) for d in docs if d not in self.inbound and d not in self.cancelled]
		return sorted(used)


def build_cases(cycle: str, since: str | None = None, company: str | None = None) -> dict:
	"""Upsert an Intel Case per anchor (and per orphan member document). `since` limits to anchors modified on/after it; `company` restricts to one company."""
	graph = Graph(cycle)
	stats = {"cases": 0, "created": 0, "updated": 0, "measured": 0, "unmeasured": 0, "orphans": 0}
	covered: set = set()
	for ctx in _anchor_cases(graph, since, covered, company):
		_upsert(cycle, ctx, stats)
	for ctx in _orphan_cases(graph, since, covered, company):
		stats["orphans"] += 1
		_upsert(cycle, ctx, stats)
	return stats


def _doc_rows(doctype: str, since: str | None, company: str | None = None) -> list:
	meta = frappe.get_meta(doctype)
	fields = ["name", "creation"] + (["company"] if meta.has_field("company") else [])
	filters = {"modified": [">=", since]} if since else {}
	if company and meta.has_field("company"):
		filters["company"] = company
	return frappe.get_all(doctype, filters=filters, fields=fields, order_by="creation asc", limit_page_length=0)


def _anchor_cases(graph: Graph, since, covered: set, company=None):
	for row in _doc_rows(graph.anchor_doctype, since, company):
		start = (graph.anchor_doctype, row.name)
		docs = graph.component(start)
		covered.update(docs)
		ctx = CaseCtx(None, row.get("company"), start[0], start[1], docs, graph.used(docs))
		ctx.anchored = row.creation
		yield ctx


def _orphan_cases(graph: Graph, since, covered: set, company=None):
	for doctype in sorted(graph.members - {graph.anchor_doctype}):
		for row in _doc_rows(doctype, since, company):
			start = (doctype, row.name)
			if start in covered or graph.touches_anchor(start):  # (with `since`, anchors outside the window are not covered)
				continue
			docs = graph.component(start)
			covered.update(docs)
			company = row.get("company")
			ctx = CaseCtx(None, company, doctype, row.name, docs, graph.used(docs))
			ctx.anchored = row.creation
			yield ctx


def pack_in_force(cycle: str, company: str | None, at) -> str | None:
	"""Pack with the greatest effective_from <= `at` among Signed/Superseded, unless its successor was already effective."""
	if not company:
		return None
	packs = frappe.get_all(
		PACK,
		filters={"cycle": cycle, "company": company, "status": ["in", IN_FORCE], "effective_from": ["<=", at]},
		fields=["name", "previous_pack", "effective_from"],
		order_by="effective_from desc, creation desc",
		limit_page_length=0,
	)
	replaced = {p.previous_pack for p in packs if p.previous_pack}
	live = [p for p in packs if p.name not in replaced]
	return live[0].name if live else None


def _upsert(cycle: str, ctx: CaseCtx, stats: dict) -> None:
	pack = pack_in_force(cycle, ctx.company, ctx.anchored)
	ts = _event_span(ctx.docs)
	values = {
		"pack": pack,
		"company": ctx.company,
		"status": "Measured" if pack else "Unmeasured",
		"path_signature": signature(ctx.used),
		"first_ts": ts[0],
		"last_ts": ts[1],
	}
	fp = fingerprint(cycle, ctx.anchor_doctype, ctx.anchor_name)
	name = frappe.db.get_value(CASE, {"fingerprint": fp})
	if name:
		doc = frappe.get_doc(CASE, name)
		doc.update(values)
		if not pack:  # unmeasured: no verdicts, no stale flags
			doc.update({"path_ok": 0, "roles_ok": 0, "approvals_ok": 0, "conforms": 0, "deviations": None})
		doc.save(ignore_permissions=True)
		stats["updated"] += 1
	else:
		frappe.get_doc(
			{
				"doctype": CASE,
				"cycle": cycle,
				"anchor_doctype": ctx.anchor_doctype,
				"anchor_name": ctx.anchor_name,
				"fingerprint": fp,
				**values,
			}
		).insert(ignore_permissions=True)
		stats["created"] += 1
	stats["cases"] += 1
	stats["measured" if pack else "unmeasured"] += 1


def signature(used: list) -> str:
	"""Distinct transitions of the case as text: `(new) > Purchase Order | Material Request > Purchase Order [Mapper]`."""
	parts = {f"{'(new)' if a == NEW else a} > {b}" + ("" if a == NEW else f" [{kind}]") for a, b, kind, *_ in used}
	return " | ".join(sorted(parts))


def _event_span(docs: list):
	first = last = None
	for doctype, names in _by_doctype(docs).items():
		rows = frappe.db.sql(
			"select min(ts), max(ts) from `tabIntel Event` where ref_doctype = %s and ref_name in %s", (doctype, names)
		)
		lo, hi = rows[0]
		if lo and (first is None or lo < first):
			first = lo
		if hi and (last is None or hi > last):
			last = hi
	return first, last


def _by_doctype(docs: list) -> dict:
	out: dict = {}
	for doctype, name in docs:
		out.setdefault(doctype, []).append(name)
	return {k: tuple(v) for k, v in out.items()}


def case_ctx(graph: Graph, case) -> CaseCtx:
	"""Rebuild the in-memory context of a stored case."""
	start = (case.anchor_doctype, case.anchor_name)
	docs = graph.component(start)
	return CaseCtx(case.name, case.company, start[0], start[1], docs, graph.used(docs), case.pack)
