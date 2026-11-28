# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Named business-path variants and their resolution to extracted transitions."""

import frappe

from flowlane.intel import nodes


def resolve_variant_steps(variant_name: str, cycle: str | None = None, index=None) -> list[dict]:
	"""Each step plus `available`: an active transition with the same from/to/kind exists.

	Matching is by from/to/kind for every kind (method-agnostic), which is robust to
	several mapper methods or link specs producing the same edge. Transitions are doctype-level, so
	`from_subtype` / `to_subtype` never change which transition resolves; they ride along on the step
	(with `from_node` / `to_node` ids), and a sub-type the cycle does not list makes the step unavailable.
	`index` (a nodes.NodeIndex of the cycle) avoids reloading member rows when resolving many variants.
	"""
	filters = {"variant_name": variant_name}
	if cycle:
		filters["cycle"] = cycle
	variant = frappe.get_all("Intel Variant", filters=filters, pluck="name", limit=1)
	if not variant:
		frappe.throw(f"Intel Variant {variant_name} not found")
	doc = frappe.get_doc("Intel Variant", variant[0])
	steps = sorted(doc.steps, key=lambda s: s.sequence)
	listed = _listed_nodes(doc.cycle, steps, index)
	return [_resolve(step, listed) for step in steps]


def variant_available(variant_name: str, cycle: str | None = None) -> bool:
	return all(step["available"] for step in resolve_variant_steps(variant_name, cycle))


def find_transition(
	from_doctype: str, to_doctype: str, kind: str, method: str | None = None
) -> tuple[str | None, bool]:
	"""Return (transition name, active), deterministic.

	`method` is an optional substring hint. Otherwise prefer active, non-dynamic transitions whose
	method lives in the source doctype's own module, then the shortest method name.
	"""
	rows = frappe.get_all(
		"Intel Transition",
		filters={"from_doctype": from_doctype, "to_doctype": to_doctype, "kind": kind},
		fields=["name", "active", "method", "is_dynamic"],
	)
	if method:
		hinted = [r for r in rows if method in (r.method or "")]
		rows = hinted or rows
	own = f".{frappe.scrub(from_doctype)}.{frappe.scrub(from_doctype)}."
	rows.sort(
		key=lambda r: (
			-int(r.active or 0),
			int(r.is_dynamic or 0),
			0 if own in (r.method or "") else 1,
			len(r.method or ""),
			r.name,
		)
	)
	return (rows[0].name, bool(rows[0].active)) if rows else (None, False)


def _listed_nodes(cycle: str, steps: list, index=None) -> set | None:
	"""Node ids the cycle lists, loaded only when some step names a sub-type."""
	if not any(step.get("from_subtype") or step.get("to_subtype") for step in steps):
		return None
	if index is None or index.cycle != cycle:
		index = nodes.NodeIndex(cycle)
	return index.node_ids() | {nodes.NEW}


def _resolve(step, listed: set | None) -> dict:
	name, active = find_transition(step.from_doctype, step.to_doctype, step.kind, step.get("method"))
	from_subtype, to_subtype = step.get("from_subtype") or None, step.get("to_subtype") or None
	from_node = nodes.node_id(step.from_doctype, from_subtype)
	to_node = nodes.node_id(step.to_doctype, to_subtype)
	listed_ok = listed is None or ((not from_subtype or from_node in listed) and (not to_subtype or to_node in listed))
	return {
		"sequence": step.sequence,
		"from_doctype": step.from_doctype,
		"to_doctype": step.to_doctype,
		"from_subtype": from_subtype,
		"to_subtype": to_subtype,
		"from_node": from_node,
		"to_node": to_node,
		"kind": step.kind,
		"transition": name,
		"available": active and listed_ok,
	}
