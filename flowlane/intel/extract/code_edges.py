"""`Code` transitions: documents built by hand in app code, hook handlers and override classes (inferred, never run)."""

import frappe

from flowlane.intel.extract import hooks
from flowlane.intel.extract.handbuilt import controller_doctype_for, scan_source
from flowlane.intel.extract.mappers import iter_modules, read_source

KIND = "Code"
DEFAULT_STANDARD_APPS = "frappe\nerpnext\nhrms\ncrm\npayments\nlending\nindia_compliance\neducation\nhealthcare\nwebshop"
# a pair already explained by one of these is not drawn again as a standard-app Code edge
EXPLAINED_KINDS = ("Mapper", "Header Link", "Link Field")


def standard_apps() -> set[str]:
	value = frappe.db.get_single_value("Intel Settings", "standard_apps") or DEFAULT_STANDARD_APPS
	return {line.strip() for line in value.splitlines() if line.strip()}


def is_custom_app(app: str | None) -> bool:
	return bool(app) and app not in standard_apps()


def add_code_edges(seen: dict, put, apps: list[str]) -> None:
	"""Add one Code row per hand-built document whose two DocTypes exist on this site.

	Standard-app hits on a pair a Mapper / Header Link / Link Field already explains are dropped (ERPNext builds many
	documents by hand behind its own mappers). A custom app's hit is kept even then: it is a separate automation
	(e.g. "on submit, a Sales Order raises a Material Request") that the map must show.
	"""
	standard = standard_apps()
	explained = {(r["from_doctype"], r["to_doctype"]) for r in seen.values() if r["kind"] in EXPLAINED_KINDS}
	exists = _DoctypeCache()
	for app, hit in _all_hits(apps):
		custom = app not in standard
		pair = (hit.from_doctype, hit.to_doctype)
		if (not custom and pair in explained) or not (exists(hit.from_doctype) and exists(hit.to_doctype)):
			continue
		child, field = _link(hit.to_doctype, hit.link_field)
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
			is_custom_app=int(custom),
			inferred_via=hit.via,
		)


def mark_overrides(seen: dict) -> None:
	"""A transition whose method an app replaces through override_whitelisted_methods keeps its row, marked with the
	replacement: the original path still describes the documents, but the code that runs is the app's."""
	overrides = hooks.method_overrides()
	for row in seen.values():
		row["overridden_by"] = overrides.get(row["method"])


def _all_hits(apps: list[str]):
	"""(app, hit): hook handlers and override classes first, so their `via` wins over a plain file scan of the same line."""
	yield from hooks.handler_hits()
	yield from hooks.override_hits()
	for app in apps:
		for path, module in iter_modules(frappe.get_app_path(app)):
			source = read_source(path)
			if source:
				for hit in scan_source(source, module, path, controller_doctype_for(path)):
					yield app, hit


def _link(to_doctype: str, link_field: str | None) -> tuple[str | None, str | None]:
	"""(link_child_doctype, link_field) as the miner reads them: `table.field` names a child column of the target."""
	if not link_field:
		return None, None
	meta = frappe.get_meta(to_doctype)
	if "." not in link_field:
		return (to_doctype if meta.has_field(link_field) else None), link_field
	table, field = link_field.split(".", 1)
	df = meta.get_field(table)
	if df and df.fieldtype in ("Table", "Table MultiSelect") and frappe.get_meta(df.options).has_field(field):
		return df.options, field
	return None, field


class _DoctypeCache:
	def __init__(self):
		self.known = set(frappe.get_all("DocType", pluck="name"))

	def __call__(self, doctype: str) -> bool:
		return doctype in self.known
