from contextlib import contextmanager

import frappe

FLAG = "intel_design_write"


def _is_intel_map(map: str | None) -> bool:
	return bool(map and frappe.db.get_value("Flowlane Process Map", map, "intel_role"))


def _throw(map: str) -> None:
	frappe.throw(
		frappe._(
			"This map is managed by Process Intel — edit it in /flowlane/intel/design/{0}"
		).format(map),
		title=frappe._("Managed by Process Intel"),
	)


def assert_not_intel_map(map: str) -> None:
	"""Block classic-editor writes to maps owned by the Process Intel Designer."""
	if _is_intel_map(map):
		_throw(map)


@contextmanager
def intel_write():
	"""Mark writes as coming from the Intel Designer so doc guards let them pass."""
	previous = frappe.flags.get(FLAG)
	frappe.flags[FLAG] = True
	try:
		yield
	finally:
		frappe.flags[FLAG] = previous


def validate_map_step(doc, method=None) -> None:
	if not frappe.flags.get(FLAG) and _is_intel_map(doc.process_map):
		_throw(doc.process_map)


def validate_process_map(doc, method=None) -> None:
	if not frappe.flags.get(FLAG) and doc.get("intel_role"):
		_throw(doc.name)
