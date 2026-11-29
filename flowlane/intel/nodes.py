# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Cycle nodes: a business step is a DocType, or a DocType narrowed to one sub-type value.

Node ids
--------
A cycle member without a discriminator is one node whose id is the DocType name (P2P/O2C: unchanged).
A member with `discriminator_field` + `discriminator_values` (newline list) is one node per listed value,
id `f"{doctype}·{value}"` (U+00B7), label "Stock Entry · Manufacture". The same DocType may appear in
several member rows (e.g. Stock Entry·Transfer in the Stock lane, Stock Entry·Manufacture in the
Manufacturing lane); rows of one DocType must share the discriminator field. A row with a field but no
values counts as undiscriminated. A document whose discriminator value is not listed is not a member of
the cycle (`doc_node` -> None), unless the DocType also has an undiscriminated row (catch-all).

Edge rule (see `edge_pairs`)
----------------------------
Transitions are extracted per DocType pair (from_doctype -> to_doctype, kind). In a cycle graph each
transition becomes edges between node ids:

1. Candidate pairs = from-nodes of from_doctype x to-nodes of to_doctype (`__new__` is one plain node).
   Loop kinds (Amend, Return) on the same DocType pair each node only with itself: an amended
   Stock Entry·Manufacture is a Stock Entry·Manufacture.
2. Named pairs = the (from node, to node) pairs that some variant step of the cycle names for that
   (from_doctype, to_doctype, kind), method-agnostic. A step's `from_subtype` / `to_subtype` picks one
   node; a step without one names every node of that DocType.
3. If some variant step names the (from_doctype, to_doctype, kind) triple, only the named candidates
   become edges (a sub-typed doctype-level transition never fans out into a cross product the business
   does not run). A named triple whose pairs match no candidate (a sub-type the cycle does not list)
   yields no edge.
   If no step names it, the transition is explored outside any variant (in_variant False): between plain
   DocType nodes as before; when either end is sub-typed, as ONE edge per transition (fan-out capped),
   from the first listed from-node to the first listed to-node, preferring a to-node different from the
   from-node so a same-DocType hand-off (Stock Entry -> Stock Entry) does not read as a loop.
4. Edge id = the transition name when both ends are plain DocType nodes (P2P/O2C byte-identical);
   otherwise `f"{transition}|{from node}|{to node}"`, and the edge also carries `transition`.

Loading
-------
`NodeIndex(cycle)` reads the cycle's member rows once; mining, cases, checks and stats build one per
run. The module-level helpers build a fresh index per call (fine for one-off reads, not for loops).

Missing DocTypes
----------------
A member whose DocType does not exist on the site (HTP / EXP without the hrms app) is dropped by `NodeIndex`
(`missing` lists it), so graphs, mining, cases and stats never query a table that is not there.

Membership filters
------------------
`CHILD_FILTERS` claims a document by its child rows (Journal Entry by `Journal Entry Account.reference_type`); applied
by `govern.cases.Membership`, so cases, checks and stats see one owner per document.

Status flow (E3)
----------------
A member row flagged `status_flow` is one node per status of the DocType (`CRM Deal·Won`), read from the site's status
records in position order (explicit `discriminator_values` win); see flowlane.intel.status. Its nodes carry
`status: {position, type}`; type Open marks a start node, Won / Lost an end node. Status rows list no values in the
catalogue, so `discriminator_fields()` (mining) ignores them: a status is a moment, not a property of the document.
`edge_pairs` gives an unnamed Status Change transition the position ladder (each status to the next).

`member_filters` generalises the per-cycle document filters (MEMBER_FILTERS, e.g. Payment Entry
party_type per cycle) with the discriminator: a sub-typed member claims only documents whose value is listed.
"""

import frappe

SEP = "·"
NEW = "__new__"
LOOP_KINDS = ("Amend", "Return")
STATUS_KIND = "Status Change"
# (cycle, member doctype) -> extra filters a document must match to belong to that cycle
MEMBER_FILTERS = {
	("P2P", "Payment Entry"): {"party_type": "Supplier"},
	("O2C", "Payment Entry"): {"party_type": "Customer"},
	("EXP", "Payment Entry"): {"party_type": "Employee"},
	# a quotation handed over from a CRM deal (ERPNext CRM integration field); a site without the field claims none
	("DEAL", "Quotation"): {"crm_deal": ["is", "set"]},
}
# (cycle, member doctype) -> claim by the document's child rows: `child`.`field` must have a value in `include` (when
# given) and none in `exclude`. A Journal Entry belongs to the cycle whose documents it references (R30, one owner):
# payroll journals to HTP, claim / advance journals to EXP. One referencing both is HTP's (Payroll Entry wins: the
# payroll run is the larger business event and HRMS books it); a journal referencing neither is in no cycle. An employee
# payment against a journal (salary paid per employee against the accrual) is not an expense payment.
CHILD_FILTERS = {
	("HTP", "Journal Entry"): {"child": "Journal Entry Account", "field": "reference_type", "include": ["Payroll Entry"]},
	("EXP", "Journal Entry"): {
		"child": "Journal Entry Account",
		"field": "reference_type",
		"include": ["Expense Claim", "Employee Advance"],
		"exclude": ["Payroll Entry"],
	},
	("EXP", "Payment Entry"): {"child": "Payment Entry Reference", "field": "reference_doctype", "exclude": ["Journal Entry"]},
}
# DocTypes without a company field: a case anchored on one takes the company of the user in this owner field (else the
# document owner): that user's default company, else the site default (roadmap §4.7.4, R48)
COMPANY_OWNER_FIELDS = {"CRM Lead": "lead_owner", "CRM Deal": "deal_owner"}
MEMBER_FIELDS = [
	"member_doctype",
	"default_lane_hint",
	"is_start",
	"is_end",
	"discriminator_field",
	"discriminator_values",
	"system_booked",
	"status_flow",
]


def node_id(doctype: str, subtype: str | None = None) -> str:
	return f"{doctype}{SEP}{subtype}" if subtype else doctype


def split(node: str) -> tuple[str, str | None]:
	doctype, _, subtype = node.partition(SEP)
	return doctype, subtype or None


def label(node: str) -> str:
	doctype, subtype = split(node)
	return f"{doctype} · {subtype}" if subtype else doctype


class NodeIndex:
	"""One cycle's member rows, loaded once: nodes, discriminators, document -> node."""

	def __init__(self, cycle: str):
		self.cycle = cycle
		rows = _member_rows(cycle)
		# members whose DocType is not on this site (its app, e.g. hrms, is not installed) are left out everywhere
		wanted = list({r.member_doctype for r in rows if r.member_doctype})
		present = set(frappe.get_all("DocType", filters={"name": ["in", wanted or [""]]}, pluck="name"))
		self.rows = [r for r in rows if r.member_doctype in present]
		self.missing = list(dict.fromkeys(r.member_doctype for r in rows if r.member_doctype not in present))
		self._by_doctype: dict = {}
		for row in self.rows:
			self._by_doctype.setdefault(row.member_doctype, []).append(row)
		self._statuses = {r.member_doctype: _status_records(r) for r in self.rows if r.get("status_flow")}

	@property
	def doctypes(self) -> list[str]:
		return list(self._by_doctype)

	def member_nodes(self) -> list[dict]:
		"""One entry per listed sub-type value (or one with subtype None), in member order, unique by node id."""
		entries, seen = [], set()
		for row in self.rows:
			records = self._statuses.get(row.member_doctype, {}) if row.get("status_flow") else {}
			for subtype in self._values(row) or [None]:
				node = node_id(row.member_doctype, subtype)
				if node in seen:
					continue
				seen.add(node)
				entries.append(
					{
						"id": node,
						"doctype": row.member_doctype,
						"subtype": subtype,
						"lane_hint": row.default_lane_hint,
						"is_start": bool(row.is_start),
						"is_end": bool(row.is_end),
						"system_booked": bool(row.get("system_booked")),
					}
				)
				if subtype in records:
					entries[-1].update(_status_traits(records[subtype]))
		return entries

	def status_doctypes(self) -> set[str]:
		"""Member DocTypes whose statuses are steps (rows flagged `status_flow`)."""
		return set(self._statuses)

	def _values(self, row) -> list[str]:
		"""Listed sub-type values; a status-flow row without listed values takes the site's status records."""
		listed = _values(row)
		if listed or not row.get("status_flow"):
			return listed
		return list(self._statuses.get(row.member_doctype, {}))

	def node_ids(self) -> set[str]:
		return {entry["id"] for entry in self.member_nodes()}

	def field(self, doctype: str) -> str | None:
		"""The discriminator field of a DocType that has at least one sub-typed row (catch-all row or not)."""
		return next((r.discriminator_field for r in self._by_doctype.get(doctype, []) if self._values(r)), None)

	def discriminator(self, doctype: str) -> tuple[str | None, list[str] | None]:
		"""(field, listed values) for a sub-typed member; (None, None) when any row of it is undiscriminated."""
		rows = self._by_doctype.get(doctype, [])
		if not rows or any(not self._values(r) for r in rows):
			return None, None
		values = [v for r in rows for v in self._values(r)]
		return rows[0].discriminator_field, list(dict.fromkeys(values))

	def doc_node(self, doctype: str, doc_or_values) -> str | None:
		"""Node id of a document in the cycle, or None when it is not a member (unlisted sub-type value).

		`doc_or_values` is a Document, a dict of field values, or the document name (value read from the DB).
		"""
		rows = self._by_doctype.get(doctype)
		if not rows:
			return None
		field = self.field(doctype)
		if not field:
			return doctype
		return self.node_for_value(doctype, _value_of(doctype, doc_or_values, field))

	def node_for_value(self, doctype: str, value) -> str | None:
		rows = self._by_doctype.get(doctype, [])
		if any(value in self._values(r) for r in rows):
			return node_id(doctype, value)
		return doctype if any(not self._values(r) for r in rows) else None

	def child_filter(self, doctype: str) -> dict | None:
		"""CHILD_FILTERS entry of a member DocType (claim by child rows), or None."""
		return CHILD_FILTERS.get((self.cycle, doctype))

	def system_booked(self) -> set[str]:
		"""Node ids the application books by itself (member rows flagged `system_booked`): role checks skip them."""
		out = set()
		for row in self.rows:
			if row.system_booked:
				out.update(node_id(row.member_doctype, v) for v in self._values(row) or [None])
		return out

	def member_filters(self, doctype: str) -> dict:
		"""Filters a document of `doctype` must match to belong to the cycle (discriminator + MEMBER_FILTERS)."""
		filters = dict(MEMBER_FILTERS.get((self.cycle, doctype), {}))
		field, values = self.discriminator(doctype)
		if field:
			filters[field] = ["in", values]
		return filters


def member_nodes(cycle: str) -> list[dict]:
	return NodeIndex(cycle).member_nodes()


def discriminator(cycle: str, doctype: str) -> tuple[str | None, list[str] | None]:
	return NodeIndex(cycle).discriminator(doctype)


def doc_node(cycle: str, doctype: str, doc_or_values) -> str | None:
	return NodeIndex(cycle).doc_node(doctype, doc_or_values)


def member_filters(cycle: str, doctype: str) -> dict:
	return NodeIndex(cycle).member_filters(doctype)


def discriminator_fields() -> dict[str, str]:
	"""DocType -> discriminator field over every cycle (rows of one DocType agree; validated on Intel Cycle)."""
	rows = frappe.get_all(
		"Intel Cycle Member",
		filters={"parenttype": "Intel Cycle", "discriminator_field": ["is", "set"]},
		fields=["member_doctype", "discriminator_field", "discriminator_values"],
		order_by="parent asc, idx asc",
	)
	out: dict = {}
	for row in rows:
		if _values(row):
			out.setdefault(row.member_doctype, row.discriminator_field)
	return out


def from_label(text: str) -> str:
	"""Inverse of `label`: "Stock Entry · Manufacture" -> "Stock Entry·Manufacture"."""
	doctype, sep, subtype = text.partition(f" {SEP} ")
	return node_id(doctype, subtype) if sep else text


def nodes_by_doctype(node_ids) -> dict[str, list[str]]:
	grouped: dict[str, list[str]] = {}
	for node in node_ids:
		grouped.setdefault(split(node)[0], []).append(node)
	return grouped


def step_nodes(doctype: str, subtype: str | None, grouped: dict) -> list[str]:
	"""Nodes a variant step end names: its sub-type node, else every node of the DocType."""
	return [node_id(doctype, subtype)] if subtype else grouped.get(doctype, [doctype])


def edge_pairs(from_nodes: list, to_nodes: list, kind: str, named: set | None) -> list[tuple[str, str]]:
	"""(from node, to node) pairs one doctype-level transition yields; `named` is None when no variant step
	names its (from_doctype, to_doctype, kind). Rule in the module docstring."""
	if kind in LOOP_KINDS and from_nodes == to_nodes:
		candidates = [(n, n) for n in from_nodes]
	else:
		candidates = [(f, t) for f in from_nodes for t in to_nodes]
	if named is not None:
		return [pair for pair in candidates if pair in named]
	if kind == STATUS_KIND:
		return list(zip(from_nodes, from_nodes[1:], strict=False))
	if len(candidates) <= 1 or not _subtyped(from_nodes + to_nodes) or kind in LOOP_KINDS and from_nodes == to_nodes:
		return candidates
	source = from_nodes[0]
	target = next((t for t in to_nodes if t != source), to_nodes[0])
	return [(source, target)]


def _subtyped(node_list: list) -> bool:
	return any(split(n)[1] for n in node_list)


def edge_id(transition: str, from_node: str, to_node: str, from_doctype: str, to_doctype: str) -> str:
	if (from_node, to_node) == (from_doctype, to_doctype):
		return transition
	return f"{transition}|{from_node}|{to_node}"


def _status_records(row) -> dict:
	"""{status: {position, type}} of a status-flow member, in position order (none when its DocType has no log spec)."""
	from flowlane.intel import status

	field = row.discriminator_field or (status.spec(row.member_doctype) or {}).get("status_field")
	row.discriminator_field = field
	return {s.name: {"position": s.position, "type": s.type} for s in status.statuses(row.member_doctype)}


def _status_traits(record: dict) -> dict:
	from flowlane.intel.status import START_TYPES, TERMINAL_TYPES

	return {"status": record, "is_start": record["type"] in START_TYPES, "is_end": record["type"] in TERMINAL_TYPES}


def _member_rows(cycle: str) -> list:
	return frappe.get_all(
		"Intel Cycle Member",
		filters={"parent": cycle, "parenttype": "Intel Cycle"},
		fields=MEMBER_FIELDS,
		order_by="idx asc",
	)


def _values(row) -> list[str]:
	if not row.discriminator_field:
		return []
	return [v.strip() for v in (row.discriminator_values or "").splitlines() if v.strip()]


def _value_of(doctype: str, doc_or_values, field: str):
	if isinstance(doc_or_values, str):
		return frappe.db.get_value(doctype, doc_or_values, field)
	return (doc_or_values or {}).get(field)
