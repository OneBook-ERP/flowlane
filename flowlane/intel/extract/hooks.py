"""Code edges behind hooks: `doc_events` handlers, `override_doctype_class`, `override_whitelisted_methods`.

Hook paths are resolved to files and parsed, never imported. A path that does not resolve (typo, lambda, `"*"`
wildcard, app not installed) is skipped.
"""

import os
from dataclasses import dataclass

import frappe

from flowlane.intel.extract.handbuilt import CodeHit, scan_function_tree, scan_tree
from flowlane.intel.extract.scan import ParsedFiles

SKIP_MODULE = "flowlane.intel."  # the scanner's own package, as in mappers.SKIP_PACKAGES


@dataclass
class HookTarget:
	doctype: str
	event: str
	dotted_path: str
	app: str


def handler_targets() -> list[HookTarget]:
	out = []
	for key, events in (frappe.get_hooks("doc_events") or {}).items():
		for doctype in key if isinstance(key, list | tuple) else [key]:
			if doctype == "*" or not isinstance(events, dict):
				continue
			for event, paths in events.items():
				for path in paths if isinstance(paths, list | tuple) else [paths]:
					if isinstance(path, str) and "." in path:
						out.append(HookTarget(doctype, event, path, path.split(".", 1)[0]))
	return out


def handler_hits(files: ParsedFiles | None = None) -> list[tuple[str, CodeHit]]:
	"""(app, hit) for documents the doc_events handlers build. The app is the handler's own app: a custom app's hook
	pointing at an ERPNext helper reads as ERPNext (rare; the hook declarer is not tracked)."""
	files = files or ParsedFiles()
	out = []
	for target in handler_targets():
		module, function = target.dotted_path.rsplit(".", 1)
		found = _module_tree(module, files)
		if not found:
			continue
		tree, path = found
		hits = scan_function_tree(tree, module, path, function, target.doctype, f"Hook:{target.event}")
		out += [(target.app, hit) for hit in hits]
	return out


def doctype_overrides() -> dict[str, str]:
	"""doctype -> dotted path of the class that replaces its controller (the last app wins, as in Frappe)."""
	hooks = frappe.get_hooks("override_doctype_class") or {}
	return {dt: paths[-1] for dt, paths in hooks.items() if isinstance(paths, list) and paths and isinstance(paths[-1], str)}


def override_hits(files: ParsedFiles | None = None) -> list[tuple[str, CodeHit]]:
	"""(app, hit) for documents the override controller classes build."""
	files = files or ParsedFiles()
	out = []
	for doctype, dotted in doctype_overrides().items():
		if "." not in dotted:
			continue
		module, cls = dotted.rsplit(".", 1)
		found = _module_tree(module, files)
		if not found:
			continue
		tree, path = found
		prefix = f"{module}.{cls}."
		hits = scan_tree(tree, module, path, controller_doctype=doctype, controller_class=cls)
		out += [(module.split(".", 1)[0], hit) for hit in hits if hit.method.startswith(prefix)]
	return out


def method_overrides() -> dict[str, str]:
	"""original whitelisted method -> its replacement (the last app wins)."""
	hooks = frappe.get_hooks("override_whitelisted_methods") or {}
	out = {}
	for original, paths in hooks.items():
		paths = paths if isinstance(paths, list) else [paths]
		if paths and isinstance(paths[-1], str):
			out[original] = paths[-1]
	return out


def _module_tree(dotted: str, files: ParsedFiles):
	"""(parsed module, file path) of a dotted module of an installed app, or None."""
	path = _module_file(dotted)
	tree = files.get(path, keep=True) if path else None
	return (tree, path) if tree is not None else None


def _module_file(dotted: str) -> str | None:
	app, *parts = dotted.split(".")
	if app not in frappe.get_installed_apps() or not parts or dotted.startswith(SKIP_MODULE):
		return None
	base = frappe.get_app_path(app, *parts)
	for path in (base + ".py", os.path.join(base, "__init__.py")):
		if os.path.isfile(path):
			return path
	return None
