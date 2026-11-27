# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Named business-path variants and their resolution to extracted transitions."""

import frappe


def resolve_variant_steps(variant_name: str, cycle: str | None = None) -> list[dict]:
	"""Each step plus `available`: an active transition with the same from/to/kind exists.

	Matching is by from/to/kind for every kind (method-agnostic), which is robust to
	several mapper methods or link specs producing the same edge.
	"""
	filters = {"variant_name": variant_name}
	if cycle:
		filters["cycle"] = cycle
	variant = frappe.get_all("Intel Variant", filters=filters, pluck="name", limit=1)
	if not variant:
		frappe.throw(f"Intel Variant {variant_name} not found")
	steps = frappe.get_doc("Intel Variant", variant[0]).steps
	return [_resolve(step) for step in sorted(steps, key=lambda s: s.sequence)]


def variant_available(variant_name: str, cycle: str | None = None) -> bool:
	return all(step["available"] for step in resolve_variant_steps(variant_name, cycle))


def find_transition(from_doctype: str, to_doctype: str, kind: str) -> tuple[str | None, bool]:
	"""Return (transition name, active); active transitions are preferred."""
	rows = frappe.get_all(
		"Intel Transition",
		filters={"from_doctype": from_doctype, "to_doctype": to_doctype, "kind": kind},
		fields=["name", "active"],
		order_by="active desc, name asc",
		limit=1,
	)
	return (rows[0].name, bool(rows[0].active)) if rows else (None, False)


def _resolve(step) -> dict:
	name, active = find_transition(step.from_doctype, step.to_doctype, step.kind)
	return {
		"sequence": step.sequence,
		"from_doctype": step.from_doctype,
		"to_doctype": step.to_doctype,
		"kind": step.kind,
		"transition": name,
		"available": active,
	}
