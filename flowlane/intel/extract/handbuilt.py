"""Pure AST scanner for documents code builds by hand: `frappe.new_doc("X")`, `frappe.get_doc({"doctype": "X"})`.

The source DocType comes from the controller class the call sits in, from a `frappe.get_doc("Y", ...)` fetched in the
same function, or (hook handlers) from the caller. No source, no hit: a plain utility is never guessed.
"""

import ast
import json
import os
import re
from dataclasses import dataclass

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
SOURCE_GETTERS = ("get_doc", "get_cached_doc", "get_last_doc")
# text a file must contain to hold a hand-built target the scanner reads (cheap pre-filter before parsing)
TARGET_TEXT = re.compile(r"new_doc\s*\(|get_doc\s*\(\s*(\{|dict\s*\(|doctype\s*=)")
DOCTYPE_MODULE = re.compile(r"[/\\]doctype[/\\](\w+)[/\\](\w+)\.py$")


@dataclass
class CodeHit:
	from_doctype: str
	to_doctype: str
	method: str
	function: str
	source_file: str
	source_line: int
	link_field: str | None
	via: str
	is_whitelisted: bool


@dataclass
class Source:
	doctype: str
	var: str | None  # the variable holding the source document (`self`, `doc`, `so`)
	via: str


def scan_source(
	source: str, module_path: str, source_file: str, controller_doctype: str | None = None, controller_class: str | None = None
) -> list[CodeHit]:
	"""Every hand-built document of a module whose source DocType can be read. `controller_class` names an override
	class that is not a plain `Document` subclass."""
	tree = parse(source)
	return scan_tree(tree, module_path, source_file, controller_doctype, controller_class) if tree else []


def scan_tree(
	tree, module_path: str, source_file: str, controller_doctype: str | None = None, controller_class: str | None = None
) -> list[CodeHit]:
	"""`scan_source` on an already parsed module (the extractor parses each file once for every scanner)."""
	hits = []
	for top in tree.body:
		if isinstance(top, FUNCS):
			hits += _Scope(top, f"{module_path}.{top.name}", source_file).hits()
		elif isinstance(top, ast.ClassDef):
			is_controller = bool(controller_doctype) and _is_controller(top, controller_doctype, controller_class)
			for fn in (n for n in top.body if isinstance(n, FUNCS)):
				scope = _Scope(fn, f"{module_path}.{top.name}.{fn.name}", source_file)
				hits += scope.hits(Source(controller_doctype, "self", "Controller") if is_controller else None)
	return sorted(hits, key=lambda h: h.source_line)


def scan_function(
	source: str, module_path: str, source_file: str, function: str, from_doctype: str, via: str
) -> list[CodeHit]:
	"""Hand-built documents of one top-level function whose first argument is a `from_doctype` document (a doc_events
	handler), following direct calls to functions of the same module one level deep."""
	tree = parse(source)
	return scan_function_tree(tree, module_path, source_file, function, from_doctype, via) if tree else []


def scan_function_tree(tree, module_path: str, source_file: str, function: str, from_doctype: str, via: str) -> list[CodeHit]:
	funcs = {n.name: n for n in tree.body if isinstance(n, FUNCS)} if tree else {}
	fn = funcs.get(function)
	if fn is None:
		return []
	params = [*fn.args.posonlyargs, *fn.args.args]
	var = params[0].arg if params else None
	hits = _Scope(fn, f"{module_path}.{function}", source_file).hits(Source(from_doctype, var, via))
	for callee, callee_var in _local_calls(fn, funcs, var):
		if callee_var is None:  # the hooked document is not handed on: its targets have no known source
			continue
		scope = _Scope(funcs[callee], f"{module_path}.{callee}", source_file)
		hits += scope.hits(Source(from_doctype, callee_var, via))
	return sorted(hits, key=lambda h: h.source_line)


def controller_doctype_for(path: str) -> str | None:
	""".../doctype/<snake>/<snake>.py -> the DocType name in the sibling <snake>.json."""
	match = DOCTYPE_MODULE.search(path)
	if not match or match.group(1) != match.group(2):
		return None
	try:
		with open(path[: -len(".py")] + ".json", encoding="utf-8") as f:
			name = json.load(f).get("name")
	except (OSError, ValueError, AttributeError):
		return None
	return name if isinstance(name, str) else None


class _Scope:
	"""One function or method: its hand-built targets, their source and the link field written back."""

	def __init__(self, fn, method: str, source_file: str):
		self.fn = fn
		self.method = method
		self.source_file = source_file
		self.whitelisted = any(_call_name(_unwrap(d)) == "whitelist" for d in fn.decorator_list)
		self.nodes = list(ast.walk(fn))
		self.assigned = {id(n.value): name for n in self.nodes if (name := _assigned_name(n))}

	def hits(self, forced: Source | None = None) -> list[CodeHit]:
		out = []
		for call in (n for n in self.nodes if isinstance(n, ast.Call)):
			target = _target(call)
			if target is None:
				continue
			to_doctype, values = target
			source = forced or self._fetched_source(to_doctype)
			if source is None or source.doctype == to_doctype:
				continue
			out.append(
				CodeHit(
					from_doctype=source.doctype,
					to_doctype=to_doctype,
					method=self.method,
					function=self.fn.name,
					source_file=self.source_file,
					source_line=call.lineno,
					link_field=self._link_field(self.assigned.get(id(call)), values, source.var),
					via=source.via,
					is_whitelisted=self.whitelisted,
				)
			)
		return out

	def _fetched_source(self, to_doctype: str) -> Source | None:
		"""A `frappe.get_doc("Y", ...)` (or cached / last) in the function with a literal Y other than the target:
		the one whose `.name` the function writes, else the first."""
		via = "Whitelisted" if self.whitelisted else "Function"
		fetched = []
		for call in sorted((n for n in self.nodes if isinstance(n, ast.Call)), key=lambda c: (c.lineno, c.col_offset)):
			if _call_name(call) in SOURCE_GETTERS and call.args:
				doctype = _literal_str(call.args[0])
				if doctype and doctype != to_doctype:
					fetched.append(Source(doctype, self.assigned.get(id(call)), via))
		named = {n.value.id for n in self.nodes if isinstance(n, ast.Attribute) and n.attr == "name" and isinstance(n.value, ast.Name)}
		return next((f for f in fetched if f.var in named), fetched[0] if fetched else None)

	def _link_field(self, target_var: str | None, values, source_var: str | None) -> str | None:
		if not source_var:
			return None
		is_ref = lambda node: _is_name_of(node, source_var)  # noqa: E731
		header, child = [], []
		if values is not None:
			for key, value in values:
				if is_ref(value):
					header.append(key)
				for row in value.elts if isinstance(value, ast.List | ast.Tuple) else []:
					child += [f"{key}.{f}" for f, v in _pairs(row) if is_ref(v)]
		if target_var:
			header += self._assigned_fields(target_var, is_ref)
			child += self._appended_fields(target_var, is_ref)
		return (header or child or [None])[0]

	def _assigned_fields(self, var: str, is_ref) -> list[str]:
		return [t.attr for t, value in self._attr_assigns() if _is_attr_of(t, var) and is_ref(value)]

	def _appended_fields(self, var: str, is_ref) -> list[str]:
		"""`<var>.append("table", {"f": src.name})`, or `row = <var>.append("table", {})` then `row.f = src.name`."""
		out, rows = [], {}
		for call in (n for n in self.nodes if isinstance(n, ast.Call)):
			func = call.func
			if not (isinstance(func, ast.Attribute) and func.attr == "append" and _is_name(func.value, var) and call.args):
				continue
			table = _literal_str(call.args[0])
			if not table:
				continue
			if len(call.args) > 1:
				out += [f"{table}.{f}" for f, v in _pairs(call.args[1]) if is_ref(v)]
			if id(call) in self.assigned:
				rows[self.assigned[id(call)]] = table
		for t, value in self._attr_assigns():
			if isinstance(t.value, ast.Name) and t.value.id in rows and is_ref(value):
				out.append(f"{rows[t.value.id]}.{t.attr}")
		return out

	def _attr_assigns(self):
		for n in self.nodes:
			if isinstance(n, ast.Assign):
				for t in n.targets:
					if isinstance(t, ast.Attribute):
						yield t, n.value


def _local_calls(fn, funcs: dict, var: str | None) -> list[tuple[str, str | None]]:
	"""(callee, its parameter holding the source document) for direct calls to other top-level functions of the module."""
	out = {}
	for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call)):
		name = call.func.id if isinstance(call.func, ast.Name) else None
		if name not in funcs or name == fn.name or name in out:
			continue
		params = [a.arg for a in funcs[name].args.args]
		passed = None
		for i, arg in enumerate(call.args):
			if var and _is_name(arg, var) and i < len(params):
				passed = params[i]
		for kw in call.keywords:
			if var and kw.arg in params and _is_name(kw.value, var):
				passed = kw.arg
		out[name] = passed
	return list(out.items())


def _target(call) -> tuple[str, list | None] | None:
	"""(to doctype, [(key, value node)] of an inline values dict) of a hand-built document call, else None."""
	name = _call_name(call)
	if name == "new_doc" and call.args:
		doctype = _literal_str(call.args[0])
		return (doctype, None) if doctype else None
	if name == "get_doc" and not call.args and call.keywords:  # frappe.get_doc(doctype="X", ...)
		values = [(kw.arg, kw.value) for kw in call.keywords if kw.arg]
		doctype = next((_literal_str(v) for k, v in values if k == "doctype"), None)
		return (doctype, values) if doctype else None
	if name == "get_doc" and call.args:
		values = _pairs(call.args[0])
		doctype = next((_literal_str(v) for k, v in values if k == "doctype"), None)
		return (doctype, values) if doctype else None
	return None


def _assigned_name(node) -> str | None:
	"""`x = <value>` or `x: T = <value>` -> "x"."""
	if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
		return node.targets[0].id
	if isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
		return node.target.id
	return None


def _pairs(node) -> list[tuple[str, ast.AST]]:
	"""Literal-key entries of a `{...}` or `dict(...)` node."""
	if isinstance(node, ast.Dict):
		return [(k.value, v) for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and isinstance(k.value, str)]
	if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
		return [(kw.arg, kw.value) for kw in node.keywords if kw.arg]
	return []


def _call_name(node) -> str | None:
	"""`frappe.<name>(...)` or a bare `<name>(...)`."""
	if not isinstance(node, ast.Call):
		return node.id if isinstance(node, ast.Name) else _frappe_attr(node)
	func = node.func
	return func.id if isinstance(func, ast.Name) else _frappe_attr(func)


def _frappe_attr(node) -> str | None:
	if isinstance(node, ast.Attribute) and _is_name(node.value, "frappe"):
		return node.attr
	return None


def _unwrap(node):
	return node.func if isinstance(node, ast.Call) else node


def _is_controller(cls, doctype: str, controller_class: str | None) -> bool:
	if cls.name in (controller_class, re.sub(r"[^A-Za-z0-9]", "", doctype)):
		return True
	return any(_base_name(b).endswith("Document") for b in cls.bases)


def _base_name(node) -> str:
	return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _is_name_of(node, var: str) -> bool:
	return isinstance(node, ast.Attribute) and node.attr == "name" and _is_name(node.value, var)


def _is_attr_of(node, var: str) -> bool:
	return isinstance(node, ast.Attribute) and _is_name(node.value, var)


def _is_name(node, var: str) -> bool:
	return isinstance(node, ast.Name) and node.id == var


def _literal_str(node) -> str | None:
	return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def parse(source: str):
	try:
		return ast.parse(source)
	except (SyntaxError, ValueError):
		return None
