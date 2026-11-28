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
3. If any candidate pair is named, only the named candidates become edges (a sub-typed doctype-level
   transition never fans out into a cross product the business does not run).
   If none is named, every candidate pair becomes an edge for exploration, with in_variant False.
4. Edge id = the transition name when both ends are plain DocType nodes (P2P/O2C byte-identical);
   otherwise `f"{transition}|{from node}|{to node}"`, and the edge also carries `transition`.

Membership filters
------------------
`member_filters` generalises the per-cycle document filters (MEMBER_FILTERS, e.g. Payment Entry
party_type per cycle) with the discriminator: a sub-typed member claims only documents whose value is listed.
"""

import frappe

SEP = "·"
NEW = "__new__"
LOOP_KINDS = ("Amend", "Return")
# (cycle, member doctype) -> extra filters a document must match to belong to that cycle
MEMBER_FILTERS = {
	("P2P", "Payment Entry"): {"party_type": "Supplier"},
	("O2C", "Payment Entry"): {"party_type": "Customer"},
}
MEMBER_FIELDS = [
	"member_doctype",
	"default_lane_hint",
	"is_start",
	"is_end",
	"discriminator_field",
	"discriminator_values",
]


def node_id(doctype: str, subtype: str | None = None) -> str:
	return f"{doctype}{SEP}{subtype}" if subtype else doctype


def split(node: str) -> tuple[str, str | None]:
	doctype, _, subtype = node.partition(SEP)
	return doctype, subtype or None


def label(node: str) -> str:
	doctype, subtype = split(node)
	return f"{doctype} · {subtype}" if subtype else doctype


def member_nodes(cycle: str) -> list[dict]:
	"""One entry per listed sub-type value (or one with subtype None), in member order, unique by node id."""
	entries, seen = [], set()
	for row in _member_rows(cycle):
		for subtype in _values(row) or [None]:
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
				}
			)
	return entries


def discriminator(cycle: str, doctype: str) -> tuple[str | None, list[str] | None]:
	"""(field, listed values) for a sub-typed member; (None, None) when any row of it is undiscriminated."""
	rows = [r for r in _member_rows(cycle) if r.member_doctype == doctype]
	if not rows or any(not _values(r) for r in rows):
		return None, None
	values = [v for r in rows for v in _values(r)]
	return rows[0].discriminator_field, list(dict.fromkeys(values))


def doc_node(cycle: str, doctype: str, doc_or_values) -> str | None:
	"""Node id of a document in the cycle, or None when it is not a member (unlisted sub-type value).

	`doc_or_values` is a Document, a dict of field values, or the document name (value read from the DB).
	"""
	rows = [r for r in _member_rows(cycle) if r.member_doctype == doctype]
	if not rows:
		return None
	field = next((r.discriminator_field for r in rows if _values(r)), None)
	if not field:
		return doctype
	value = _value_of(doctype, doc_or_values, field)
	if any(value in _values(r) for r in rows):
		return node_id(doctype, value)
	return doctype if any(not _values(r) for r in rows) else None


def member_filters(cycle: str, doctype: str) -> dict:
	"""Filters a document of `doctype` must match to belong to `cycle` (discriminator + MEMBER_FILTERS)."""
	filters = dict(MEMBER_FILTERS.get((cycle, doctype), {}))
	field, values = discriminator(cycle, doctype)
	if field:
		filters[field] = ["in", values]
	return filters


def nodes_by_doctype(node_ids) -> dict[str, list[str]]:
	grouped: dict[str, list[str]] = {}
	for node in node_ids:
		grouped.setdefault(split(node)[0], []).append(node)
	return grouped


def step_nodes(doctype: str, subtype: str | None, grouped: dict) -> list[str]:
	"""Nodes a variant step end names: its sub-type node, else every node of the DocType."""
	return [node_id(doctype, subtype)] if subtype else grouped.get(doctype, [doctype])


def edge_pairs(from_nodes: list, to_nodes: list, kind: str, named: set) -> list[tuple[str, str]]:
	"""(from node, to node) pairs one doctype-level transition yields; rule in the module docstring."""
	if kind in LOOP_KINDS and from_nodes == to_nodes:
		candidates = [(n, n) for n in from_nodes]
	else:
		candidates = [(f, t) for f in from_nodes for t in to_nodes]
	chosen = [pair for pair in candidates if pair in named]
	return chosen or candidates


def edge_id(transition: str, from_node: str, to_node: str, from_doctype: str, to_doctype: str) -> str:
	if (from_node, to_node) == (from_doctype, to_doctype):
		return transition
	return f"{transition}|{from_node}|{to_node}"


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
