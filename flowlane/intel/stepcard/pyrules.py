"""Rules that block a step, read from Python code with `ast` (never imported or run).

A rule is a `frappe.throw(...)`, a `frappe.msgprint(..., raise_exception=...)` or a `raise <Name>Error(...)`, with its
enclosing method, the nearest `if` test (negated in an `else`) and the message literal (`_("...")` unwrapped).

Sources: the DocType controller class and the bases it imports from the same app (R57), an `override_doctype_class`
class, `doc_events` handlers, and Server Scripts (stored Python, parsed the same way).
"""

import ast
import os
import textwrap
from dataclasses import dataclass, field

import frappe

from flowlane.intel.extract import handbuilt, hooks
from flowlane.intel.extract.mappers import read_source
from flowlane.intel.stepcard import origin
from flowlane.intel.stepcard.origin import compact

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
LIFECYCLE = (
	"autoname",
	"before_naming",
	"before_insert",
	"after_insert",
	"before_validate",
	"validate",
	"before_save",
	"on_update",
	"before_submit",
	"on_submit",
	"before_update_after_submit",
	"on_update_after_submit",
	"before_cancel",
	"on_cancel",
	"on_trash",
	"on_change",
)
OPS = {ast.Eq: "=", ast.NotEq: "≠", ast.Gt: ">", ast.GtE: "≥", ast.Lt: "<", ast.LtE: "≤", ast.In: "in", ast.NotIn: "not in"}
SCRIPT_FN = "__script__"
_TREES: dict = {}


@dataclass
class Rule:
	method: str
	line: int
	kind: str  # throw | msgprint | raise
	message: str
	condition: str | None = None
	plain: str | None = None
	events: list = field(default_factory=list)
	owner_class: str | None = None
	path: str | None = None


# ---------------------------------------------------------------- pure AST


def rules_in_function(fn, method: str, label_of=None) -> list[Rule]:
	"""Every blocking call in one function body, with the nearest enclosing `if` test."""
	out: list[Rule] = []
	_visit(fn.body, [], method, out, label_of or (lambda f: f))
	return out


def _visit(stmts: list, conds: list, method: str, out: list, label_of) -> None:
	for stmt in stmts:
		if isinstance(stmt, (*FUNCS, ast.ClassDef)):
			continue  # a nested function runs elsewhere
		if isinstance(stmt, ast.If):
			_scan_expr(stmt.test, conds, method, out, label_of)
			_visit(stmt.body, [*conds, (stmt.test, False)], method, out, label_of)
			_visit(stmt.orelse, [*conds, (stmt.test, True)], method, out, label_of)
			continue
		children = [getattr(stmt, name, None) for name in ("body", "orelse", "finalbody", "handlers")]
		nested = [c for c in children if isinstance(c, list) and c]
		if nested:
			for part in nested:
				body = [s for h in part for s in h.body] if part and isinstance(part[0], ast.ExceptHandler) else part
				_visit(body, conds, method, out, label_of)
			for expr in _header_exprs(stmt):
				_scan_expr(expr, conds, method, out, label_of)
			continue
		if isinstance(stmt, ast.Raise):
			rule = _raise_rule(stmt, conds, method, label_of)
			if rule:
				out.append(rule)
			continue
		_scan_expr(stmt, conds, method, out, label_of)


def _header_exprs(stmt) -> list:
	"""The expressions of a compound statement's own line (`for x in ...`, `with ...`)."""
	if isinstance(stmt, ast.For | ast.AsyncFor):
		return [stmt.iter]
	if isinstance(stmt, ast.While):
		return [stmt.test]
	return []


def _scan_expr(node, conds: list, method: str, out: list, label_of) -> None:
	for call in (n for n in ast.walk(node) if isinstance(n, ast.Call)):
		kind = _blocking_kind(call)
		if kind:
			out.append(_rule(call, kind, _message_arg(call), conds, method, label_of))


def _blocking_kind(call: ast.Call) -> str | None:
	name = _func_name(call.func)
	if name == "throw":
		return "throw"
	if name == "msgprint":
		raise_kw = next((k.value for k in call.keywords if k.arg == "raise_exception"), None)
		if raise_kw is None and len(call.args) >= 3:
			raise_kw = call.args[2]
		if raise_kw is not None and not _falsy(raise_kw):
			return "msgprint"
	return None


def _func_name(func) -> str | None:
	if isinstance(func, ast.Name):
		return func.id
	if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "frappe":
		return func.attr
	return None


def _falsy(node) -> bool:
	return isinstance(node, ast.Constant) and not node.value


def _message_arg(call: ast.Call):
	kw = next((k.value for k in call.keywords if k.arg in ("msg", "message")), None)
	return call.args[0] if call.args else kw


def _raise_rule(stmt: ast.Raise, conds: list, method: str, label_of) -> Rule | None:
	exc = stmt.exc
	if exc is None:
		return None
	target = exc.func if isinstance(exc, ast.Call) else exc
	name = target.attr if isinstance(target, ast.Attribute) else target.id if isinstance(target, ast.Name) else None
	if not name or not name.endswith("Error") or not isinstance(exc, ast.Call):
		return None  # `raise e` re-raises; a bare class carries no message
	rule = _rule(stmt, "raise", exc.args[0] if exc.args else None, conds, method, label_of)
	rule.message = f"{name}: {rule.message}" if rule.message else name
	return rule


def _rule(node, kind: str, msg_node, conds: list, method: str, label_of) -> Rule:
	test, negated = conds[-1] if conds else (None, False)
	condition = None
	if test is not None:
		text = ast.unparse(test)
		condition = f"not ({text})" if negated else text
	return Rule(
		method=method,
		line=node.lineno,
		kind=kind,
		message=message_text(msg_node),
		condition=condition,
		plain=plain_condition(test, negated, label_of) if test is not None else None,
	)


def message_text(node) -> str:
	"""The message as written: literals and `_("...")` unwrapped (placeholders kept), else the expression."""
	if node is None:
		return ""
	if isinstance(node, ast.Constant) and isinstance(node.value, str):
		return node.value
	if isinstance(node, ast.Call):
		name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else None
		if name == "_" and node.args:
			return message_text(node.args[0])
		if name == "format" and isinstance(node.func, ast.Attribute):
			return message_text(node.func.value)
	if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
		left = message_text(node.left)
		right = message_text(node.right) if isinstance(node.op, ast.Add) else ""
		return f"{left}{right}" if isinstance(node.op, ast.Add) else left
	if isinstance(node, ast.JoinedStr):
		return "".join(v.value if isinstance(v, ast.Constant) else "{…}" for v in node.values)
	return "{" + ast.unparse(node) + "}"


def plain_condition(test, negated: bool, label_of) -> str | None:
	"""Plain English for `not self.<f>`, `self.<f>` and `self.<f> <op> <literal>` (R61); None otherwise."""
	if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
		return plain_condition(test.operand, not negated, label_of)
	field_name = _doc_field(test)
	if field_name:
		return f"{label_of(field_name)} is {'not ' if negated else ''}set"
	if isinstance(test, ast.Compare) and len(test.ops) == 1:
		field_name = _doc_field(test.left)
		op = OPS.get(type(test.ops[0]))
		try:
			value = ast.literal_eval(test.comparators[0])
		except (ValueError, SyntaxError, TypeError):
			return None
		if field_name and op:
			text = f"{label_of(field_name)} {op} {value!r}"
			return f"not ({text})" if negated else text
	return None


def _doc_field(node) -> str | None:
	"""`self.x` / `doc.x` (also `self.doc.x`), or `self.get("x")`."""
	if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "doc"):
		return node.attr
	if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
		owner = node.func.value
		if isinstance(owner, ast.Name) and owner.id in ("self", "doc") and node.args and isinstance(node.args[0], ast.Constant):
			return str(node.args[0].value)
	return None


def class_node(tree, name: str):
	return next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)


def imported_names(tree) -> dict[str, str]:
	"""local name -> dotted module it was imported from (`from a.b import C` -> {"C": "a.b"})."""
	out = {}
	for node in tree.body:
		if isinstance(node, ast.ImportFrom) and node.module and not node.level:
			for alias in node.names:
				out[alias.asname or alias.name] = f"{node.module}.{alias.name}"
	return out


def calls_self(fn) -> set[str]:
	"""Methods a function calls on `self` (`self.x()`)."""
	return {
		n.func.attr
		for n in ast.walk(fn)
		if isinstance(n, ast.Call)
		and isinstance(n.func, ast.Attribute)
		and isinstance(n.func.value, ast.Name)
		and n.func.value.id == "self"
	}


def calls_super(fn, name: str) -> bool:
	return any(
		isinstance(n, ast.Call)
		and isinstance(n.func, ast.Attribute)
		and n.func.attr == name
		and isinstance(n.func.value, ast.Call)
		and isinstance(n.func.value.func, ast.Name)
		and n.func.value.func.id == "super"
		for n in ast.walk(fn)
	)


# ---------------------------------------------------------------- class chain (files)


@dataclass
class ChainClass:
	name: str
	path: str
	node: ast.ClassDef


class ClassChain:
	"""The class and its bases, depth-first, while they resolve to files of the same app (R57)."""

	def __init__(self, path: str, class_name: str, resolve=None):
		self.app = origin.app_of_file(path)
		self.resolve = resolve or _resolve_module_file
		self.classes: list[ChainClass] = []
		self._seen: set = set()
		self._walk(path, class_name)

	def _walk(self, path: str, class_name: str) -> None:
		key = (path, class_name)
		tree = load_tree(path)
		if key in self._seen or tree is None:
			return
		node = class_node(tree, class_name)
		if node is None:
			return
		self._seen.add(key)
		self.classes.append(ChainClass(class_name, path, node))
		imports = imported_names(tree)
		for base in node.bases:
			if not isinstance(base, ast.Name):
				continue
			if class_node(tree, base.id) is not None:
				self._walk(path, base.id)
				continue
			dotted = imports.get(base.id)
			base_path = self.resolve(dotted.rsplit(".", 1)[0]) if dotted else None
			if base_path and origin.app_of_file(base_path) == self.app:
				self._walk(base_path, dotted.rsplit(".", 1)[1])

	def methods(self):
		"""(ChainClass, method node) in effect: a base method the subclass redefines without super() is dropped."""
		blocked: set = set()
		for cls in self.classes:
			own = [n for n in cls.node.body if isinstance(n, FUNCS)]
			for fn in own:
				if fn.name not in blocked:
					yield cls, fn
			for fn in own:
				if not calls_super(fn, fn.name):
					blocked.add(fn.name)

	def rules(self, label_of=None) -> list[Rule]:
		methods = list(self.methods())
		graph: dict = {}
		for _cls, fn in methods:
			graph.setdefault(fn.name, set()).update(calls_self(fn))
		events = _events_by_method(graph)
		out = []
		for cls, fn in methods:
			for rule in rules_in_function(fn, f"{cls.name}.{fn.name}", label_of):
				rule.events = events.get(fn.name, [])
				rule.owner_class = cls.name
				rule.path = cls.path
				out.append(rule)
		return out


def _events_by_method(graph: dict) -> dict:
	"""method -> lifecycle events that reach it through `self.x()` calls."""
	out: dict = {}
	for event in LIFECYCLE:
		if event not in graph:
			continue
		seen, todo = set(), [event]
		while todo:
			name = todo.pop()
			if name in seen:
				continue
			seen.add(name)
			todo += [c for c in graph.get(name, ()) if c in graph]
		for name in seen:
			out.setdefault(name, []).append(event)
	return out


def load_tree(path: str):
	origin.note_file(path)
	try:
		mtime = os.path.getmtime(path)
	except OSError:
		return None
	cached = _TREES.get(path)
	if cached and cached[0] == mtime:
		return cached[1]
	source = read_source(path)
	tree = handbuilt.parse(source) if source is not None else None
	_TREES[path] = (mtime, tree)
	return tree


def _resolve_module_file(dotted: str) -> str | None:
	try:
		return hooks._module_file(dotted)
	except Exception:
		return None


# ---------------------------------------------------------------- site: controller, hooks, server scripts


def controller_rules(doctype: str, json_path: str | None) -> list[dict]:
	"""Rules of the controller class (and same-app bases), plus those of an `override_doctype_class` class."""
	label_of = _labeler(doctype)
	out = []
	class_name = doctype.replace(" ", "").replace("-", "")
	if json_path:
		py = json_path[: -len(".json")] + ".py"
		if os.path.isfile(py):
			out += [_item(r, r.path, None) for r in ClassChain(py, class_name).rules(label_of)]
	classes = [(hooks.doctype_overrides().get(doctype), "override_doctype_class")]
	classes += [(dotted, "extend_doctype_class") for dotted in extension_classes(doctype)]
	for dotted, via in classes:
		if dotted and "." in dotted:
			module, cls = dotted.rsplit(".", 1)
			path = _resolve_module_file(module)
			if path:
				out += [_item(r, r.path, via) for r in ClassChain(path, cls).rules(label_of)]
	return out


def extension_classes(doctype: str) -> list[str]:
	"""Dotted paths of `extend_doctype_class` mixins for the DocType (Frappe v16), in app order."""
	out = []
	for app in frappe.get_installed_apps():
		paths = (frappe.get_hooks("extend_doctype_class", default={}, app_name=app) or {}).get(doctype) or []
		out += [p for p in (paths if isinstance(paths, list | tuple) else [paths]) if isinstance(p, str)]
	return out


def hook_rules(doctype: str) -> list[dict]:
	label_of = _labeler(doctype)
	out = []
	for target in hooks.handler_targets():
		if target.doctype != doctype:
			continue
		module, function = target.dotted_path.rsplit(".", 1)
		path = _resolve_module_file(module)
		tree = load_tree(path) if path else None
		fn = next((n for n in tree.body if isinstance(n, FUNCS) and n.name == function), None) if tree else None
		if fn is None:
			continue
		for rule in rules_in_function(fn, target.dotted_path, label_of):
			rule.events = [target.event]
			out.append(_item(rule, path, f"doc_events:{target.event}"))
	return out


def _item(rule: Rule, path: str, via: str | None) -> dict:
	return compact(
		{
			"key": f"rule:{origin.relative(path)}:{rule.line}",
			"kind": "Python",
			"rule_kind": rule.kind,
			"method": rule.method,
			"events": rule.events,
			"via": via,
			"condition": rule.condition,
			"plain": rule.plain,
			"message": rule.message,
			"origin": origin.app_tag(origin.app_of_file(path)),
			"source": origin.file_source(path, rule.line),
		}
	)


def _labeler(doctype: str):
	meta = frappe.get_meta(doctype)
	return lambda f: meta.get_label(f) if meta.has_field(f) else f


def server_script_items(doctype: str) -> dict:
	"""{rules, created, scripts}: DocType Event and Permission Query scripts on the DocType, API and Scheduler Event
	scripts whose code names it (R62)."""
	rows = frappe.get_all(
		"Server Script",
		filters={"script_type": ["in", list(SCRIPT_TYPES)]},
		fields=[
			"name", "script_type", "reference_doctype", "doctype_event", "api_method", "event_frequency", "script", "module",
			"modified", "disabled",
		],
		order_by="name asc",
	)
	mine = [r for r in rows if _names_doctype(r, doctype)]
	out = {"rules": [], "created": [], "scripts": []}
	label_of = _labeler(doctype)
	for r in mine:
		tag = origin.record_tag(r.module, False)
		event = _script_event(r)
		src = origin.record_source("Server Script", r.name, r.modified)
		# a disabled script is still the consultant's to judge (R65): listed, flagged, never counted as running
		out["scripts"].append(
			compact({"key": f"server_script:{r.name}", "name": r.name, "event": event, "disabled": r.disabled, "origin": tag, "source": src})
		)
		tree = _script_tree(r.script)
		if tree is None:
			out["scripts"][-1]["error"] = "does not parse"
			continue
		fn = tree.body[0]
		for rule in rules_in_function(fn, f"Server Script {r.name}", label_of):
			out["rules"].append(
				compact(
					{
						"key": f"rule:server_script:{r.name}:{rule.line - 1}",
						"kind": "Server Script",
						"rule_kind": rule.kind,
						"method": r.name,
						"events": [event],
						"disabled": r.disabled,
						"condition": rule.condition,
						"plain": rule.plain,
						"message": rule.message,
						"origin": tag,
						"source": {**src, "line": rule.line - 1},
					}
				)
			)
		out["created"] += _created(tree, r, doctype, tag, src)
	return out


SCRIPT_TYPES = ("DocType Event", "Permission Query", "API", "Scheduler Event")


def _script_event(row) -> str:
	if row.script_type == "DocType Event":
		return row.doctype_event
	if row.script_type == "API":
		return f"API {row.api_method}"
	if row.script_type == "Scheduler Event":
		return f"Scheduler {row.event_frequency or ''}".strip()
	return row.script_type


def _names_doctype(row, doctype: str) -> bool:
	if row.script_type in ("DocType Event", "Permission Query"):
		return row.reference_doctype == doctype
	return f'"{doctype}"' in (row.script or "") or f"'{doctype}'" in (row.script or "")


def _script_tree(script: str | None):
	body = textwrap.indent(script or "pass", "\t") or "\tpass"
	return handbuilt.parse(f"def {SCRIPT_FN}(doc):\n{body}\n")


def _created(tree, row, doctype: str, tag: str, src: dict) -> list[dict]:
	if row.script_type == "DocType Event":
		hits = handbuilt.scan_function_tree(tree, f"server_script:{row.name}", row.name, SCRIPT_FN, doctype, "Server Script")
	else:
		hits = [h for h in handbuilt.scan_tree(tree, f"server_script:{row.name}", row.name) if h.from_doctype == doctype]
	return [
		compact(
			{
				"key": f"created:server_script:{row.name}:{h.source_line - 1}",
				"to_doctype": h.to_doctype,
				"via": f"Server Script ({_script_event(row)}){' — disabled' if row.disabled else ''}",
				"link_field": h.link_field,
				"origin": tag,
				"source": {**src, "line": h.source_line - 1},
			}
		)
		for h in hits
	]
