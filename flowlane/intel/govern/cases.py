"""Case builder: one Intel Case per anchor document (plus orphan member documents), measured against the pack in force.

A case is the set of cycle-member documents reachable from its anchor over Intel Doc Links (both directions). See Graph.component for the walk boundaries. Cases are keyed by (cycle, anchor_doctype, anchor_name); re-runs update in place, and a full run removes the cases it no longer produces.

A doctype can be a member of several cycles (Payment Entry, Sales Order). NodeIndex.member_filters (MEMBER_FILTERS plus a
sub-typed member's discriminator) narrows which of its documents a cycle claims; an orphan case (no anchor reachable) is
formed only around a document no other cycle claims, so a customer receipt is never an unexplained P2P payment and a stand-alone Sales Order is never a P2P orphan.
"""

from dataclasses import dataclass, field

import frappe

from flowlane.intel import status
from flowlane.intel.govern.keys import fingerprint
from flowlane.intel.nodes import COMPANY_OWNER_FIELDS, STATUS_KIND, NodeIndex, label, node_id

NEW = "__new__"
CASE = "Intel Case"
PACK = "Intel Signed Pack"
IN_FORCE = ("Signed", "Superseded")
REWORK_KINDS = ("Return", "Amend")
EXCEPTION = "Intel Exception"


@dataclass
class CaseCtx:
	"""In-memory view of one case: what the checks need, independent of how it was built."""

	name: str | None
	company: str | None
	anchor_doctype: str
	anchor_name: str
	docs: list = field(default_factory=list)  # [(doctype, name)]
	used: list = field(default_factory=list)  # [(from node, to node, kind, from_name, to_name)]; from node == NEW for entries
	# node id = the DocType, or DocType·sub-type for a sub-typed member (nodes.py)
	pack: str | None = None
	notes: list = field(default_factory=list)
	anchored: object = None  # anchor creation timestamp: selects the pack in force
	node_of: dict = field(default_factory=dict)  # {(doctype, name): node id} for sub-typed documents only
	# status moves of the case's status-flow documents (E3): [(doctype, name, from node, to node, ts, user, logged)]
	moves: list = field(default_factory=list)
	span_extra: list = field(default_factory=list)  # status visit times: widen the case span

	def node(self, doc: tuple) -> str:
		return self.node_of.get(doc, doc[0])


class Membership:
	"""The documents a cycle claims: those of its member doctypes (anchor included) that match member_filters.

	Member rows are read once (nodes.NodeIndex). For a sub-typed DocType each claimed document's node id
	(Stock Entry·Manufacture) is kept in `node_of`; `node()` falls back to the DocType.
	"""

	def __init__(self, cycle: str):
		self.cycle = cycle
		self.index = NodeIndex(cycle)
		self.anchor_doctype = frappe.db.get_value("Intel Cycle", cycle, "anchor_doctype")
		# a DocType the site lacks (its app not installed) is never queried: NodeIndex drops missing members, this the anchor
		self.doctypes = {d for d in [*self.index.doctypes, self.anchor_doctype] if d and (d in self.index.doctypes or frappe.db.exists("DocType", d))}
		self.allowed: dict = {}
		self.node_of: dict = {}
		for doctype in sorted(self.doctypes):
			filters, field = self.index.member_filters(doctype), self.index.field(doctype)
			if not _has_fields(doctype, filters):
				self.allowed[doctype] = set()  # a filter on a field this site lacks (Quotation.crm_deal) claims nothing
			elif field:
				self.allowed[doctype] = self._subtyped(doctype, filters, field)
			elif filters:
				self.allowed[doctype] = set(frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=0))
			rule = self.index.child_filter(doctype)
			if rule:
				if doctype not in self.allowed:
					self.allowed[doctype] = set(frappe.get_all(doctype, pluck="name", limit_page_length=0))
				self.allowed[doctype] = _by_children(self.allowed[doctype], doctype, rule)

	def _subtyped(self, doctype: str, filters: dict, field: str) -> set:
		names = set()
		for row in frappe.get_all(doctype, filters=filters, fields=["name", field], limit_page_length=0):
			node = self.index.node_for_value(doctype, row[field])
			if node is None:
				continue
			names.add(row.name)
			if node != doctype:
				self.node_of[(doctype, row.name)] = node
		return names

	def node(self, doc: tuple) -> str:
		return self.node_of.get(doc, doc[0])

	def claims(self, node: tuple) -> bool:
		doctype, name = node
		return doctype in self.doctypes and (doctype not in self.allowed or name in self.allowed[doctype])


def _by_children(names: set, doctype: str, rule: dict) -> set:
	"""Keep the documents whose `rule["child"]` rows have a `field` value in `include` (if given) and none in `exclude`."""

	def parents(values):
		return set(
			frappe.get_all(rule["child"], filters={"parenttype": doctype, rule["field"]: ["in", values]}, pluck="parent", distinct=True, limit_page_length=0)
		)

	if rule.get("include"):
		names = names & parents(rule["include"])
	if rule.get("exclude"):
		names = names - parents(rule["exclude"])
	return names


class Graph:
	"""Doc Links between the documents a cycle claims, loaded once (links table only, never transactions)."""

	def __init__(self, cycle: str):
		self.cycle = cycle
		self.membership = Membership(cycle)
		self.anchor_doctype = self.membership.anchor_doctype
		self.members = self.membership.doctypes
		self.others = [Membership(c) for c in frappe.get_all("Intel Cycle", filters={"name": ["!=", cycle]}, pluck="name")]
		self.kinds = dict(frappe.get_all("Intel Transition", fields=["name", "kind"], as_list=True))
		self.out: dict = {}
		self.inbound: set = set()
		self.cancelled = self._cancelled()
		self._load()
		self.walks = self._walks()
		self._born: dict = {}

	def _walks(self) -> dict:
		"""{(doctype, name): [status.Visit]} for the cycle's status-flow documents (E3)."""
		out = {}
		for doctype in sorted(self.membership.index.status_doctypes()):
			names = self.membership.allowed.get(doctype, set())
			out.update(((doctype, n), v) for n, v in status.walks(doctype, names).items())
		return out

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
			if not (self.belongs(a) and self.belongs(b)):
				continue
			kind = self.kinds.get(r.transition)
			self.out.setdefault(a, []).append((b, kind))
			self.back.setdefault(b, []).append(a)
			self.adj.setdefault(a, set()).add(b)
			self.adj.setdefault(b, set()).add(a)
			if kind in REWORK_KINDS:
				self.back_rework.setdefault(b, []).append(a)
			if kind not in REWORK_KINDS:  # a document amended from / returning another one was still born somewhere else
				self.inbound.add(b)

	def belongs(self, node: tuple) -> bool:
		return self.membership.claims(node)

	def exclusive(self, node: tuple) -> bool:
		"""Claimed by this cycle and by no other one."""
		return self.belongs(node) and not any(o.claims(node) for o in self.others)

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

	def anchors_of(self, start: tuple) -> set:
		"""Anchor-type documents connected to `start` without passing through another anchor: a superset of the cases that contain it."""
		found, seen, queue = set(), {start}, [start]
		while queue:
			node = queue.pop()
			if node[0] == self.anchor_doctype:
				found.add(node)
				if node != start:
					continue
			for nxt in self.adj.get(node, ()):
				if nxt not in seen:
					seen.add(nxt)
					queue.append(nxt)
		return found

	def changed_docs(self, since: str, company: str | None = None) -> set:
		"""Member documents modified on/after `since`, plus the ends of new Doc Links and the subjects of new Events."""
		changed: set = set()
		for doctype in self.members:
			meta = frappe.get_meta(doctype)
			filters = {"modified": [">=", since]}
			if company and meta.has_field("company"):
				filters["company"] = company
			changed.update((doctype, n) for n in frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=0))
		members = list(self.members)
		links = frappe.get_all(
			"Intel Doc Link",
			filters={"creation": [">=", since], "from_doctype": ["in", members], "to_doctype": ["in", members]},
			fields=["from_doctype", "from_name", "to_doctype", "to_name"],
			limit_page_length=0,
		)
		for r in links:
			changed.update(((r.from_doctype, r.from_name), (r.to_doctype, r.to_name)))
		events = frappe.get_all("Intel Event", filters={"creation": [">=", since], "ref_doctype": ["in", members]}, fields=["ref_doctype", "ref_name"], limit_page_length=0)
		changed.update((e.ref_doctype, e.ref_name) for e in events)
		return {d for d in changed if self.belongs(d)}

	def node(self, doc: tuple) -> str:
		return self.membership.node(doc)

	def node_map(self, docs) -> dict:
		"""{(doctype, name): node id} of the sub-typed documents among `docs`."""
		return {d: self.membership.node_of[d] for d in docs if d in self.membership.node_of}

	def used(self, docs: list) -> list:
		"""Transitions inside the case as (from node, to node, kind, from_name, to_name): the path pair is node-level (R18).
		A status-flow document adds its status moves; its ends of a link are its statuses at that moment (link_nodes)."""
		inside = set(docs)
		used = [(*self.link_nodes(a, b), kind, a[1], b[1]) for a in docs for (b, kind) in self.out.get(a, ()) if b in inside]
		used += [(NEW, self.entry_node(d), "Manual", "", d[1]) for d in docs if d not in self.inbound and d not in self.cancelled]
		used += [(m[2], m[3], STATUS_KIND, m[1], m[1]) for m in self.moves(docs)]
		return sorted(used)

	def moves(self, docs) -> list:
		"""[(doctype, name, from node, to node, ts, user, logged)] of the status-flow documents among `docs`."""
		out = []
		for doc in docs:
			for a, b in status.moves(self.walks.get(doc, [])):
				out.append((doc[0], doc[1], node_id(doc[0], a.status), node_id(doc[0], b.status), b.ts, b.user, b.logged))
		return out

	def entry_node(self, doc: tuple) -> str:
		"""A status-flow document's first status; else its node."""
		visits = self.walks.get(doc)
		return node_id(doc[0], visits[0].status) if visits else self.node(doc)

	def link_nodes(self, a: tuple, b: tuple) -> tuple[str, str]:
		"""Nodes of a link a -> b: a's status when b was born and b's entry status (plain documents: their nodes)."""
		source = self.node(a)
		if a in self.walks:
			source = node_id(a[0], status.at(self.walks[a], self.born(b)))
		return source, self.entry_node(b)

	def born(self, doc: tuple):
		visits = self.walks.get(doc)
		if visits:
			return visits[0].ts
		if doc not in self._born:
			self._born[doc] = frappe.db.get_value(doc[0], doc[1], "creation")
		return self._born[doc]

	def walks_doctypes(self) -> set:
		return {d for d, _ in self.walks}

	def visit_times(self, docs) -> list:
		return [v.ts for d in docs for v in self.walks.get(d, ()) if v.ts]


def build_cases(cycle: str, since: str | None = None, company: str | None = None) -> dict:
	"""Upsert an Intel Case per anchor (and per orphan member document).

	With `since`, only the cases that contain a document modified on/after it, or a Doc Link / Event created on/after it, are
	rebuilt (a downstream-only change reaches its anchor through the links). `company` restricts to one company.
	`touched` in the result lists the names of the cases written.
	"""
	stats = {"cases": 0, "created": 0, "updated": 0, "measured": 0, "unmeasured": 0, "orphans": 0, "touched": []}
	app = frappe.db.get_value("Intel Cycle", cycle, "required_app")
	if app and app not in frappe.get_installed_apps():
		return stats  # e.g. EXP without hrms: its employee payments would be orphans of a cycle the site cannot run
	graph = Graph(cycle)
	frappe.local.intel_owner_company = {}  # owner -> default company, read once per run
	covered: set = set()
	changed = graph.changed_docs(since, company) if since else None
	for ctx in _anchor_cases(graph, changed, covered, company):
		_upsert(cycle, ctx, stats)
	for ctx in _orphan_cases(cycle, graph, changed, covered, company):
		stats["orphans"] += 1
		_upsert(cycle, ctx, stats)
	if since is None:
		stats["removed"] = _remove_unproduced(cycle, set(stats["touched"]), company)
	return stats


def _remove_unproduced(cycle: str, produced: set, company: str | None) -> int:
	"""Full run: delete the cases it no longer produces. Their unreviewed exceptions go too; reviewed ones are kept, flagged stale."""
	filters = {"cycle": cycle, **({"company": company} if company else {})}
	gone = [n for n in frappe.get_all(CASE, filters=filters, pluck="name", limit_page_length=0) if n not in produced]
	for i in range(0, len(gone), 500):
		chunk = gone[i : i + 500]
		frappe.db.delete(EXCEPTION, {"case": ["in", chunk], "status": "Unreviewed"})
		kept = frappe.get_all(EXCEPTION, filters={"case": ["in", chunk]}, pluck="name", limit_page_length=0)
		for name in kept:
			frappe.db.set_value(EXCEPTION, name, {"stale": 1, "case": None}, update_modified=False)
		frappe.db.delete(CASE, {"name": ["in", chunk]})
	return len(gone)


def _doc_info(doctype: str, name: str):
	row = frappe.db.get_value(doctype, name, _row_fields(doctype), as_dict=True)
	return _with_company(doctype, [row])[0] if row else None


def _doc_rows(doctype: str, company: str | None = None) -> list:
	meta = frappe.get_meta(doctype)
	filters = {"company": company} if company and meta.has_field("company") else {}
	rows = _with_company(doctype, frappe.get_all(doctype, filters=filters, fields=_row_fields(doctype), order_by="creation asc", limit_page_length=0))
	return [r for r in rows if not company or r.get("company") in (None, company)]


def _row_fields(doctype: str) -> list:
	meta = frappe.get_meta(doctype)
	if meta.has_field("company"):
		return ["name", "creation", "company"]
	owner = COMPANY_OWNER_FIELDS.get(doctype)
	return ["name", "creation", "owner"] + ([owner] if owner and meta.has_field(owner) else [])


def _with_company(doctype: str, rows: list) -> list:
	"""A DocType without a company field (CRM Lead / Deal) takes its owner's default company (R48)."""
	if doctype not in COMPANY_OWNER_FIELDS or frappe.get_meta(doctype).has_field("company"):
		return rows
	field = COMPANY_OWNER_FIELDS[doctype]
	for row in rows:
		row["company"] = owner_company(row.get(field) or row.get("owner"))
	return rows


def owner_company(user: str | None) -> str | None:
	"""The user's default company (User Permission / user default), else the site default company."""
	cache = getattr(frappe.local, "intel_owner_company", None)
	if cache is None:
		cache = frappe.local.intel_owner_company = {}
	if user not in cache:
		cache[user] = frappe.defaults.get_user_default("company", user) if user else frappe.defaults.get_global_default("company")
	return cache[user]


def _has_fields(doctype: str, filters: dict) -> bool:
	meta = frappe.get_meta(doctype)
	return all(meta.has_field(f) or f in ("name", "docstatus", "owner") for f in filters)


def _anchor_cases(graph: Graph, changed, covered: set, company=None):
	if graph.anchor_doctype not in graph.members:
		return  # the anchor DocType is not on this site
	if changed is None:
		rows = _doc_rows(graph.anchor_doctype, company)
	else:
		names = {a[1] for doc in changed for a in graph.anchors_of(doc)}
		rows = [r for r in (_doc_info(graph.anchor_doctype, n) for n in sorted(names)) if r and (not company or r.get("company") in (None, company))]
	for row in rows:
		start = (graph.anchor_doctype, row.name)
		if not graph.belongs(start):
			continue
		docs = graph.component(start)
		covered.update(docs)
		yield _ctx(graph, row, start, docs)


def _ctx(graph: Graph, row, start: tuple, docs: list, name=None, pack=None) -> CaseCtx:
	ctx = CaseCtx(name, row.get("company"), start[0], start[1], docs, graph.used(docs), pack, node_of=graph.node_map(docs))
	ctx.moves = graph.moves(docs)
	ctx.anchored = row.get("creation")
	ctx.span_extra = graph.visit_times(docs)
	return ctx


def _orphan_cases(cycle: str, graph: Graph, changed, covered: set, company=None):
	if changed is None:
		starts = [(d, r) for d in sorted(graph.members - {graph.anchor_doctype}) for r in _doc_rows(d, company)]
	else:
		starts = [(d, _doc_info(d, n)) for d, n in sorted(changed) if d != graph.anchor_doctype]
		starts = [(d, r) for d, r in starts if r and (not company or r.get("company") in (None, company))]
	for doctype, row in starts:
		start = (doctype, row.name)
		if start in covered or not graph.belongs(start) or graph.touches_anchor(start):  # (anchors outside the window are not covered)
			continue
		docs = graph.component(start)
		if not any(graph.exclusive(d) for d in docs):  # e.g. a stand-alone Sales Order: another cycle's document, not our orphan
			continue
		covered.update(docs)
		if changed is not None:
			doctype, row = _orphan_key(cycle, doctype, row, docs)
		yield _ctx(graph, row, (doctype, row.name), docs)


def _orphan_key(cycle: str, doctype: str, row, docs: list):
	"""An incremental run may meet an existing orphan case through a different document than the one that keyed it: reuse its key."""
	for d, n in docs:
		if frappe.db.exists(CASE, {"fingerprint": fingerprint(cycle, d, n)}):
			return d, _doc_info(d, n)
	return doctype, row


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
	ts = _span(_event_span(ctx.docs), ctx.span_extra)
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
		stats["touched"].append(doc.name)
		stats["updated"] += 1
	else:
		doc = frappe.get_doc(
			{
				"doctype": CASE,
				"cycle": cycle,
				"anchor_doctype": ctx.anchor_doctype,
				"anchor_name": ctx.anchor_name,
				"fingerprint": fp,
				**values,
			}
		).insert(ignore_permissions=True)
		stats["touched"].append(doc.name)
		stats["created"] += 1
	stats["cases"] += 1
	stats["measured" if pack else "unmeasured"] += 1


def signature(used: list) -> str:
	"""Distinct transitions of the case as text: `(new) > Purchase Order | Material Request > Purchase Order [Mapper]`
	(a sub-typed node reads `Stock Entry · Manufacture`)."""
	parts = {f"{'(new)' if a == NEW else label(a)} > {label(b)}" + ("" if a == NEW else f" [{kind}]") for a, b, kind, *_ in used}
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


def _span(events: tuple, extra: list | None) -> tuple:
	"""Event span widened by status visits (E3); unchanged when there are none."""
	if not extra:
		return events
	times = [t for t in (*events, *extra) if t]
	return min(times), max(times)


def _by_doctype(docs: list) -> dict:
	out: dict = {}
	for doctype, name in docs:
		out.setdefault(doctype, []).append(name)
	return {k: tuple(v) for k, v in out.items()}


def case_ctx(graph: Graph, case) -> CaseCtx:
	"""Rebuild the in-memory context of a stored case."""
	start = (case.anchor_doctype, case.anchor_name)
	return _ctx(graph, {"company": case.company}, start, graph.component(start), case.name, case.pack)
