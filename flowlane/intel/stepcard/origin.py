"""Standard / Configured / Custom tags and item sources for step cards (roadmap §4.8, R56).

Standard: shipped by a standard app (Intel Settings › Standard Apps) — its files on disk, or a record it installs
(system generated, no custom-app module). Configured: a record made on this site. Custom: code or fixtures of a
non-standard app.
"""

import os
from contextlib import contextmanager

import frappe

from flowlane.intel.extract.code_edges import standard_apps

STANDARD, CONFIGURED, CUSTOM = "Standard", "Configured", "Custom"


_READ: list = []  # stack of {path: mtime} sets, one per card being built (I3: files a card read are in its stamp)


@contextmanager
def track_files():
	files: dict = {}
	_READ.append(files)
	try:
		yield files
	finally:
		_READ.pop()


def note_file(path: str | None) -> None:
	if _READ and path:
		try:
			_READ[-1][path] = os.path.getmtime(path)
		except OSError:
			_READ[-1][path] = None


def files_unchanged(files: dict) -> bool:
	for path, mtime in files.items():
		try:
			now = os.path.getmtime(path)
		except OSError:
			now = None
		if now != mtime:
			return False
	return True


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


# ---------------------------------------------------------------- Custom Fields and Property Setters (R56a)


def field_origin(dt: str, fieldname: str, module: str | None, system: bool) -> dict:
	"""{origin, via?, unattributed?} of a Custom Field: a custom app's module or declaration is Custom; a user-made
	field is Configured; a standard app's declaration is Standard; any other system-generated field is Configured and
	unattributed (no installed app's code claims it)."""
	from flowlane.intel.stepcard import declared

	return _attributed(module, declared.field_apps(dt, fieldname), system, None)


def setter_origin(doc_type: str, field_name: str | None, prop: str, value, module: str | None, system: bool, before) -> dict:
	"""As field_origin, and: a setter that changes nothing is Standard; a system-generated setter a settings screen (or
	a standard app's run-time code) makes is Configured via that screen."""
	from flowlane.intel.stepcard import declared

	if str(value if value is not None else "") == str(before if before is not None else ""):
		return {"origin": STANDARD}
	apps = declared.setter_apps(doc_type, field_name, prop, value)
	site = declared.setter_site(doc_type, field_name, prop) if system else None
	return _attributed(module, apps, system, site)


def _attributed(module: str | None, apps: list[str], system: bool, site: str | None) -> dict:
	std = set(standard_apps())
	owner = module_app(module)
	if owner and owner not in std:
		return {"origin": CUSTOM, "via": owner}
	custom = [a for a in apps if a not in std]
	if custom:
		return {"origin": CUSTOM, "via": ", ".join(custom)}
	if not system:
		return {"origin": CONFIGURED}
	if apps:
		return {"origin": STANDARD, "via": ", ".join(apps)}
	if site:
		return {"origin": CONFIGURED, "via": site}
	return {"origin": CONFIGURED, "unattributed": True}
