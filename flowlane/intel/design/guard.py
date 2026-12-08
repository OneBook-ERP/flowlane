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


PROTECTED_MAP_FIELDS = (
	"intel_role", "intel_company", "intel_cycle", "intel_variants", "intel_suppressed", "intel_archived",
	"intel_catalog_version",  # signed in stage A (schema 5): set at generate / clone only (I3)
)


def validate_process_map(doc, method=None) -> None:
	"""Block on_trash of Intel maps and any non-Designer change to their Intel fields (or to classic -> Intel)."""
	if frappe.flags.get(FLAG):
		return
	if method == "on_trash":
		if doc.get("intel_role"):
			_throw(doc.name)
		return
	before = doc.get_doc_before_save()
	if not before:
		if doc.get("intel_role"):
			_throw(doc.name)
		return
	if any(_norm(before.get(f)) != _norm(doc.get(f)) for f in PROTECTED_MAP_FIELDS):
		if before.get("intel_role") or doc.get("intel_role"):
			_throw(doc.name)


def _norm(value):
	return value or None


def validate_map_entity(doc, method=None) -> None:
	"""Gap / Rule / Role row / Scope item must hang on an active Intel map, and its step must be on that map."""
	row = frappe.db.get_value(
		"Flowlane Process Map", doc.process_map, ["intel_role", "intel_archived"], as_dict=True
	)
	if not row or not row.intel_role:
		frappe.throw(frappe._("{0} is not a Process Intel map").format(doc.process_map))
	# the register migration (Plan 11) also files the gaps of archived maps, so their history stays complete
	if row.intel_archived and not frappe.flags.get("intel_register_migrating"):
		frappe.throw(frappe._("{0} is archived").format(doc.process_map))
	step = doc.get("map_step")
	if step and frappe.db.get_value("Flowlane Map Step", step, "process_map") != doc.process_map:
		frappe.throw(frappe._("Step {0} does not belong to this map").format(step))
