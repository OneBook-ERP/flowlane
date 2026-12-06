"""Standard / Configured / Custom tags and item sources for step cards (roadmap §4.8, R56).

Standard: shipped by a standard app (Intel Settings › Standard Apps) — its files on disk, or a record it installs
(system generated, no custom-app module). Configured: a record made on this site. Custom: code or fixtures of a
non-standard app.
"""

import os

import frappe

from flowlane.intel.extract.code_edges import standard_apps

STANDARD, CONFIGURED, CUSTOM = "Standard", "Configured", "Custom"


def apps_root() -> str:
	return os.path.dirname(os.path.dirname(frappe.get_app_path("frappe")))


def relative(path: str) -> str:
	"""`erpnext/erpnext/buying/...` for a file under the bench's apps folder, else the path as given."""
	root = apps_root()
	return os.path.relpath(path, root) if path and path.startswith(root + os.sep) else path


def app_of_file(path: str) -> str | None:
	rel = relative(path)
	return rel.split(os.sep, 1)[0] if rel and rel != path else None


def app_tag(app: str | None) -> str:
	return CUSTOM if app and app not in standard_apps() else STANDARD


def module_app(module: str | None) -> str | None:
	return frappe.get_cached_value("Module Def", module, "app_name") if module else None


def record_tag(module: str | None = None, system: bool = False) -> str:
	"""A record of a custom app's module is Custom; else system generated / standard is Standard, user-made Configured."""
	app = module_app(module)
	if app and app not in standard_apps():
		return CUSTOM
	return STANDARD if system else CONFIGURED


def file_source(path: str, line: int | None = None) -> dict:
	out = {"file": relative(path), "app": app_of_file(path)}
	if line:
		out["line"] = line
	return out


def record_source(doctype: str, name: str, modified=None) -> dict:
	out = {"doctype": doctype, "name": name}
	if modified:
		out["modified"] = str(modified)[:19]
	return out


def compact(item: dict) -> dict:
	"""Drop empty values (None, "", 0, False, []) except the origin, so cards stay small."""
	return {k: v for k, v in item.items() if k == "origin" or v not in (None, "", 0, False, [], {})}
