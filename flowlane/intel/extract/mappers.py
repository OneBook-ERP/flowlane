"""Pure AST scanner that finds `get_mapped_doc(...)` calls (document transitions)."""

import ast
import os
from dataclasses import dataclass

_UNRESOLVED = object()


@dataclass
class MapperHit:
	from_doctype: str | None
	to_doctype: str | None
	method: str
	link_child_doctype: str | None
	link_field: str | None
	requires_submitted: bool
	partial_allowed: bool
	condition_text: str
	is_dynamic: bool
	source_file: str
	source_line: int


def _literal(node):
	try:
		return ast.literal_eval(node)
	except (ValueError, SyntaxError, TypeError):
		return _UNRESOLVED


def _is_mapper_call(node):
	if not isinstance(node, ast.Call):
		return False
	func = node.func
	return (isinstance(func, ast.Name) and func.id == "get_mapped_doc") or (
		isinstance(func, ast.Attribute) and func.attr == "get_mapped_doc"
	)


def _resolve_mapping(arg, func_node, call):
	"""Return the ast.Dict that holds the mapping, or None."""
	if isinstance(arg, ast.Dict):
		return arg
	if isinstance(arg, ast.Name) and func_node is not None:
		found = None
		for node in ast.walk(func_node):
			if (
				isinstance(node, ast.Assign)
				and isinstance(node.value, ast.Dict)
				and (node.lineno, node.col_offset) < (call.lineno, call.col_offset)
				and any(isinstance(t, ast.Name) and t.id == arg.id for t in node.targets)
				and (found is None or node.lineno > found.lineno)
			):
				found = node
		if found is None:
			return None
		# fold in later `name["Doctype"] = {...}` additions made before the call
		keys, values = list(found.value.keys), list(found.value.values)
		for node in ast.walk(func_node):
			if (
				isinstance(node, ast.Assign)
				and isinstance(node.value, ast.Dict)
				and found.lineno < node.lineno < call.lineno
			):
				for t in node.targets:
					if (
						isinstance(t, ast.Subscript)
						and isinstance(t.value, ast.Name)
						and t.value.id == arg.id
					):
						keys.append(t.slice)
						values.append(node.value)
		return ast.Dict(keys=keys, values=values)
	return None


def _entries(mapping: ast.Dict) -> dict:
	"""doctype key -> {option key -> ast node}."""
	out = {}
	for k, v in zip(mapping.keys, mapping.values):
		key = _literal(k) if k is not None else _UNRESOLVED
		if not isinstance(key, str) or not isinstance(v, ast.Dict):
			continue
		opts = {}
		for ok, ov in zip(v.keys, v.values):
			name = _literal(ok) if ok is not None else _UNRESOLVED
			if isinstance(name, str):
				opts[name] = ov
		out[key] = opts
	return out


def _str_opt(opts, name):
	value = _literal(opts[name]) if name in opts else _UNRESOLVED
	return value if isinstance(value, str) else None


def _field_map_pairs(field_map):
	"""(key node, value node) pairs of a dict or list/tuple-of-pairs `field_map`."""
	if isinstance(field_map, ast.Dict):
		return [(k, v) for k, v in zip(field_map.keys, field_map.values) if k is not None]
	if isinstance(field_map, ast.List | ast.Tuple):
		return [
			(pair.elts[0], pair.elts[1])
			for pair in field_map.elts
			if isinstance(pair, ast.List | ast.Tuple) and len(pair.elts) == 2
		]
	return []


def _parent_link_field(opts):
	for k, v in _field_map_pairs(opts.get("field_map")):
		if _literal(k) == "parent":
			value = _literal(v)
			return value if isinstance(value, str) else None
	return None


def _requires_submitted(opts):
	validation = opts.get("validation")
	if not isinstance(validation, ast.Dict):
		return False
	for k, v in zip(validation.keys, validation.values):
		if k is not None and _literal(k) == "docstatus":
			return _literal(v) == ["=", 1]
	return False


def _build_hit(call, func_node, method, source_file):
	args = call.args
	hit = MapperHit(
		from_doctype=None,
		to_doctype=None,
		method=method,
		link_child_doctype=None,
		link_field=None,
		requires_submitted=False,
		partial_allowed=False,
		condition_text="",
		is_dynamic=False,
		source_file=source_file,
		source_line=call.lineno,
	)
	first = _literal(args[0]) if args else _UNRESOLVED
	hit.from_doctype = first if isinstance(first, str) else None
	mapping = _resolve_mapping(args[2], func_node, call) if len(args) > 2 else None
	entries = _entries(mapping) if mapping is not None else {}
	if not entries:
		hit.is_dynamic = True
		return hit

	# without a literal source doctype the header cannot be identified
	header = entries.get(hit.from_doctype) if hit.from_doctype else None
	if header is not None:
		hit.to_doctype = _str_opt(header, "doctype")
		hit.requires_submitted = _requires_submitted(header)
	hit.is_dynamic = hit.from_doctype is None or hit.to_doctype is None

	children = [o for key, o in entries.items() if hit.from_doctype is None or key != hit.from_doctype]
	linked = next((o for o in children if _parent_link_field(o)), None)
	if linked is not None:
		hit.link_field = _parent_link_field(linked)
		hit.link_child_doctype = _str_opt(linked, "doctype")
	cond_opts = linked if linked is not None and "condition" in linked else next(
		(o for o in children if "condition" in o), None
	)
	if cond_opts is not None:
		hit.condition_text = ast.unparse(cond_opts["condition"])
		hit.partial_allowed = "qty" in hit.condition_text
	return hit


def scan_source(source: str, module_path: str, source_file: str) -> list[MapperHit]:
	tree = ast.parse(source)
	hits = []
	for top in tree.body:
		if isinstance(top, ast.ClassDef):
			scopes = [n for n in top.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
		else:
			scopes = [top]
		for scope in scopes:
			is_func = isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef)
			for node in ast.walk(scope):
				if _is_mapper_call(node):
					method = f"{module_path}.{scope.name}" if is_func else module_path
					hits.append(_build_hit(node, scope if is_func else None, method, source_file))
	hits.sort(key=lambda h: h.source_line)
	return hits


SKIP_DIRS = {"node_modules", "__pycache__", "patches", "tests", "demo"}
SKIP_PACKAGES = {os.path.join("flowlane", "intel")}  # this module's own scanners and fixtures


def iter_modules(app_root: str):
	"""(file path, dotted module) of every scannable .py file under an app's package directory."""
	base = os.path.dirname(os.path.abspath(app_root))
	for dirpath, dirnames, filenames in os.walk(app_root):
		rel_dir = os.path.relpath(dirpath, base)
		dirnames[:] = sorted(
			d for d in dirnames if d not in SKIP_DIRS and os.path.join(rel_dir, d) not in SKIP_PACKAGES
		)
		for name in sorted(filenames):
			if not name.endswith(".py") or name.startswith("test_"):
				continue
			path = os.path.join(dirpath, name)
			module_path = os.path.relpath(path, base)[: -len(".py")].replace(os.sep, ".")
			if module_path.endswith(".__init__"):
				module_path = module_path[: -len(".__init__")]
			yield path, module_path


def read_source(path: str) -> str | None:
	try:
		with open(path, encoding="utf-8") as f:
			return f.read()
	except (OSError, UnicodeDecodeError):
		return None


def scan_app(app: str, app_root: str) -> list[MapperHit]:
	"""Scan every scannable .py file of `app`; `app_root` is the app's package directory."""
	hits = []
	for path, module_path in iter_modules(app_root):
		source = read_source(path)
		if source is None:
			continue
		try:
			hits.extend(scan_source(source, module_path, path))
		except (SyntaxError, ValueError):
			continue
	return hits
