"""One pass over every installed app's Python files: each file is read and parsed once, then handed to every scanner."""

import frappe

from flowlane.intel.extract import handbuilt, mappers


class ParsedFiles:
	"""Parsed modules by path. The hooks pass parses its few files first and keeps them (`keep=True`); the app walk takes
	them back, so no file is parsed twice in one run. A file no scanner could match (`wanted` is false for its text) is
	never parsed."""

	def __init__(self):
		self._kept: dict = {}

	def get(self, path: str, keep: bool = False, wanted=None):
		if path in self._kept:
			return self._kept[path] if keep else self._kept.pop(path)
		source = mappers.read_source(path)
		if source is None or (wanted and not wanted(source)):
			return None
		tree = handbuilt.parse(source)
		if keep:
			self._kept[path] = tree
		return tree


def _wanted(source: str) -> bool:
	return mappers.MARKER in source or bool(handbuilt.TARGET_TEXT.search(source))


def scan_apps(apps: list[str], files: ParsedFiles) -> tuple[list, list]:
	"""([(app, MapperHit)], [(app, CodeHit)]) for every scannable file of the apps."""
	mapper_hits, code_hits = [], []
	for app in apps:
		for path, module in mappers.iter_modules(frappe.get_app_path(app)):
			tree = files.get(path, wanted=_wanted)
			if tree is None:
				continue
			mapper_hits += [(app, hit) for hit in mappers.scan_tree(tree, module, path)]
			doctype = handbuilt.controller_doctype_for(path)
			code_hits += [(app, hit) for hit in handbuilt.scan_tree(tree, module, path, doctype)]
	return mapper_hits, code_hits
