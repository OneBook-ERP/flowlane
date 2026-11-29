"""`Code` transitions: documents built by hand in app code, hook handlers and override classes (inferred, never run)."""

import frappe

from flowlane.intel.extract import hooks

KIND = "Code"
DEFAULT_STANDARD_APPS = (
	"frappe\nerpnext\nhrms\ncrm\npayments\nlending\nindia_compliance\neducation\nhealthcare\nwebshop\nflowlane"
)
# a pair already explained by one of these is not drawn again as a standard-app Code edge
EXPLAINED_KINDS = ("Mapper", "Header Link", "Link Field")


def standard_apps() -> set[str]:
	value = frappe.db.get_single_value("Intel Settings", "standard_apps") or DEFAULT_STANDARD_APPS
	return {line.strip() for line in value.splitlines() if line.strip()}


def add_code_edges(seen: dict, put, hits: list) -> None:
	"""Add one Code row per (app, hand-built document hit) whose two DocTypes are real, standalone DocTypes.

	Standard-app hits on a pair a Mapper / Header Link / Link Field already explains are dropped (ERPNext builds many
	documents by hand behind its own mappers). A custom app's hit is kept even then: it is a separate automation
	(e.g. "on submit, a Sales Order raises a Material Request") that the map must show. Child tables and Singles
	(settings) are never edge ends: they are where a guessed source usually goes wrong.
	"""
	standard = standard_apps()
	explained = {(r["from_doctype"], r["to_doctype"]) for r in seen.values() if r["kind"] in EXPLAINED_KINDS}
	standalone = set(frappe.get_all("DocType", filters={"istable": 0, "issingle": 0}, pluck="name"))
	for app, hit in hits:
		custom = app not in standard
		pair = (hit.from_doctype, hit.to_doctype)
		if (not custom and pair in explained) or not (hit.from_doctype in standalone and hit.to_doctype in standalone):
			continue
		child, field, condition = code_link(hit.from_doctype, hit.to_doctype, hit.link_field)
		put(
			seen,
			from_doctype=hit.from_doctype,
			to_doctype=hit.to_doctype,
			kind=KIND,
			method=f"code:{hit.method}:{hit.source_line}",
			app=app,
			source_file=hit.source_file,
			source_line=hit.source_line,
			link_child_doctype=child,
			link_field=field,
			condition_text=condition,
			is_custom_app=int(custom),
			inferred_via=hit.via,
		)


def mark_overrides(seen: dict) -> None:
	"""A transition whose method an app replaces through override_whitelisted_methods keeps its row, marked with the
	replacement: the original path still describes the documents, but the code that runs is the app's. A whitelisted
	hand-built Code row matches on its method without the `code:` prefix and `:<line>` suffix."""
	overrides = hooks.method_overrides()
	for row in seen.values():
		method = row["method"]
		if row["kind"] == KIND and row.get("inferred_via") == "Whitelisted":
			method = method[len("code:") :].rsplit(":", 1)[0]
		row["overridden_by"] = overrides.get(method)


def code_link(from_doctype: str, to_doctype: str, link_field: str | None) -> tuple[str | None, str | None, str]:
	"""(link_child_doctype, link_field, condition_text) as the miner reads them.

	`table.field` names a child column of the target. The written field is mineable only when it really points at the
	source: a Link with options = source, or a Dynamic Link (its doctype column is stored as `doctype_field=<col>` so
	the miner filters on it). Any other field (Data, a Link to another DocType) keeps the field name for display but no
	child DocType, so the edge is shown and never mined: a name that merely equals a source name is not a link.
	"""
	if not link_field:
		return None, None, ""
	meta = frappe.get_meta(to_doctype)
	child, field = to_doctype, link_field
	if "." in link_field:
		table, field = link_field.split(".", 1)
		df = meta.get_field(table)
		if not df or df.fieldtype not in ("Table", "Table MultiSelect"):
			return None, field, ""
		child = df.options
	target = frappe.get_meta(child).get_field(field)
	if target and target.fieldtype == "Link" and target.options == from_doctype:
		return child, field, ""
	if target and target.fieldtype == "Dynamic Link" and target.options:
		return child, field, f"doctype_field={target.options}"
	return None, field, ""
