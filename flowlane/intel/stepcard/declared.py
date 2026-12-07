"""Which installed app declares a Custom Field or Property Setter (roadmap §4.8.7, R56a).

Frappe's `create_custom_field(s)` and `make_property_setter` save system-generated records with no module, so the
record alone cannot say who made it. Each installed app's code is parsed (never imported) for:

- install declarations — a literal DocType and fieldname (and property) in a `create_custom_field(s)` call, a
  `{DocType: [{"fieldname": …}]}` dict, a `{"dt", "fieldname"}` or `{"doc_type", "property"}` dict, a
  `make_property_setter` call, or the app's fixtures JSON;
- settings sites — `make_property_setter` calls inside a DocType controller (a settings screen, Print Format,
  Company …) or with a DocType only known at run time: the setter follows a choice made on this site.

The index is cached under a signature of the installed apps and their code roots.
"""

import ast
import glob
import hashlib
import json
import os

import frappe

from flowlane.intel.extract.code_edges import standard_apps

CACHE_KEY = "intel_step_card_declared"
MARKERS = ("insert_after", "make_property_setter", "create_custom_field", '"property"', "'property'")
SKIP_DIRS = {"node_modules", "public", "tests", "test", "__pycache__", ".git", "www", "templates"}
SKIP_PACKAGE = os.path.join("flowlane", "intel")  # the scanner's own package (demo and tests), as hooks.SKIP_MODULE
SETTER_CALLS = {"make_property_setter"}
FIELD_CALLS = {"create_custom_field"}
_FILES: dict = {}


# ---------------------------------------------------------------- index


def index() -> dict:
	"""{"fields": {"dt|fieldname": [app]}, "setters": {"dt|field|property": {app: [literal values or "*"]}},
	"sites": [{doctype, fieldname, property, app, via}]} over every installed app."""
	key = f"{CACHE_KEY}|{signature()}"
	cached = frappe.cache.get_value(key)
	if cached is None:
		cached = {"fields": {}, "setters": {}, "sites": []}
		for app in frappe.get_installed_apps():
			_merge(cached, scan_app(app, frappe.get_app_path(app)))
		cached["sites"].sort(key=lambda s: (s["app"], s["via"], s["doctype"], s["fieldname"], s["property"]))
		frappe.cache.set_value(key, cached, expires_in_sec=24 * 3600)
	return cached


def signature() -> str:
	"""Installed apps and the last change of each app's code root (a pull, checkout or commit moves .git)."""
	parts = []
	for app in frappe.get_installed_apps():
		root = os.path.dirname(frappe.get_app_path(app))
		for probe in (".git/HEAD", ".git/index", ".git/FETCH_HEAD", f"{app}/hooks.py", f"{app}/patches.txt"):
			path = os.path.join(root, probe)
			parts.append(f"{app}:{probe}:{os.path.getmtime(path) if os.path.exists(path) else '-'}")
	return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def _merge(into: dict, part: dict) -> None:
	for key, apps in part["fields"].items():
		into["fields"][key] = sorted(set(into["fields"].get(key, [])) | set(apps))
	for key, by_app in part["setters"].items():
		for app, values in by_app.items():
			_add_values(into["setters"].setdefault(key, {}), app, values)
	into["sites"] += part["sites"]


def scan_app(app: str, package_path: str) -> dict:
	"""Declarations of one app: its Python files (tests, demo and the scanner itself skipped) and fixtures JSON."""
	out = {"fields": {}, "setters": {}, "sites": []}
	for path in _python_files(package_path):
		found = _scan_file(path)
		for key in found["fields"]:
			out["fields"].setdefault(key, [app])
		for key, values in found["setters"].items():
			_add_values(out["setters"].setdefault(key, {}), app, values)
		out["sites"] += [{**s, "app": app} for s in found["sites"]]
	for path in sorted(glob.glob(os.path.join(package_path, "fixtures", "*.json"))):
		for key_kind, key, value in _fixture_keys(path):
			if key_kind == "fields":
				out["fields"].setdefault(key, [app])
			else:
				_add_values(out["setters"].setdefault(key, {}), app, [value])
	return out


def _add_values(by_app: dict, app: str, values: list[str]) -> None:
	by_app[app] = sorted(set(by_app.get(app, [])) | set(values))


def _python_files(root: str):
	for folder, dirs, files in os.walk(root):
		dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
		if SKIP_PACKAGE + os.sep in os.path.relpath(folder, os.path.dirname(root)) + os.sep:
			continue
		for name in sorted(files):
			if name.endswith(".py") and not name.startswith("test_") and not name.endswith("_test.py"):
				yield os.path.join(folder, name)


def _scan_file(path: str) -> dict:
	"""Cached per file and mtime: most files hold no marker and are never parsed."""
	try:
		mtime = os.path.getmtime(path)
	except OSError:
		return {"fields": [], "setters": {}, "sites": []}
	cached = _FILES.get(path)
	if cached and cached[0] == mtime:
		return cached[1]
	found = {"fields": [], "setters": {}, "sites": []}
	try:
		with open(path, encoding="utf-8") as f:
			text = f.read()
		if any(m in text for m in MARKERS):
			found = Declarations(path).scan(ast.parse(text))
	except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
		pass
	_FILES[path] = (mtime, found)
	return found


def _fixture_keys(path: str):
	try:
		with open(path) as f:
			rows = json.load(f)
	except (OSError, ValueError):
		return
	for row in rows if isinstance(rows, list) else []:
		if not isinstance(row, dict):
			continue
		if row.get("doctype") == "Custom Field" and row.get("dt") and row.get("fieldname"):
			yield "fields", field_key(row["dt"], row["fieldname"]), None
		elif row.get("doctype") == "Property Setter" and row.get("doc_type") and row.get("property"):
			yield "setters", setter_key(row["doc_type"], row.get("field_name"), row["property"]), str(row.get("value") or "")


def field_key(dt: str, fieldname: str) -> str:
	return f"{dt}|{fieldname}"


def setter_key(doc_type: str, field_name: str | None, prop: str) -> str:
	return f"{doc_type}|{field_name or ''}|{prop}"


# ---------------------------------------------------------------- one file


class Declarations:
	"""Literal values are followed through `for x in ("A", "B")` loops, `x = ("A", "B")` names and f-strings."""

	def __init__(self, path: str):
		self.path = path
		self.controller = _controller_doctype(path)
		self.fields: set = set()
		self.setters: dict = {}
		self.sites: list = []
		self.consts: dict = {}
		self.field_names: dict = {}  # name -> fieldnames of a list (or one dict) of field definitions in this file

	def scan(self, tree) -> dict:
		self._collect_consts(tree)
		self._visit(tree, {})
		setters = {key: sorted(values) for key, values in self.setters.items()}
		return {"fields": sorted(self.fields), "setters": setters, "sites": self.sites}

	def _collect_consts(self, tree) -> None:
		for node in ast.walk(tree):
			if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
				name = node.targets[0].id
				values = _literal_strings(node.value)
				self.consts[name] = values if name not in self.consts and values else None
		for _ in range(2):  # lists built from other lists (`a = b + [c]`) resolve on the second pass
			for node in ast.walk(tree):
				if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
					found = self._fieldnames(node.value)
					if found:
						self.field_names[node.targets[0].id] = found

	def _visit(self, node, env: dict) -> None:
		if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
			values = _literal_strings(node.iter) or self.consts.get(getattr(node.iter, "id", None))
			inner = {**env, node.target.id: values} if values else env
			for child in node.body:
				self._visit(child, inner)
			for child in node.orelse:
				self._visit(child, env)
			return
		if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
			values = self._values(node.value, env)
			if values:
				env[node.targets[0].id] = values
		if isinstance(node, ast.Call):
			self._call(node, env)
		elif isinstance(node, ast.Dict):
			self._dict(node)
		for child in ast.iter_child_nodes(node):
			self._visit(child, env)

	def _values(self, node, env: dict) -> list[str] | None:
		"""Every string the expression can be, or None when one part is only known at run time."""
		if node is None:
			return None
		if _str(node) is not None:
			return [_str(node)]
		if isinstance(node, ast.Constant) and isinstance(node.value, bool | int | float):
			return [str(int(node.value)) if isinstance(node.value, bool) else str(node.value)]
		if isinstance(node, ast.Name):
			return env.get(node.id)
		if isinstance(node, ast.JoinedStr):
			out = [""]
			for part in node.values:
				piece = [_str(part)] if _str(part) is not None else self._values(getattr(part, "value", None), env)
				if piece is None:
					return None
				out = [a + b for a in out for b in piece]
			return out
		return None

	def _call(self, node: ast.Call, env: dict) -> None:
		name = _callee(node)
		if name in FIELD_CALLS and len(node.args) >= 2 and isinstance(node.args[1], ast.Dict):
			fieldname = _dict_str(node.args[1], "fieldname")
			for dt in self._values(node.args[0], env) or []:
				if fieldname:
					self.fields.add(field_key(dt, fieldname))
		elif name in SETTER_CALLS:
			self._setter_call(node, env)

	def _setter_call(self, node: ast.Call, env: dict) -> None:
		kw = {k.arg: k.value for k in node.keywords if k.arg}
		if node.args and isinstance(node.args[0], ast.Dict):  # frappe.make_property_setter({...})
			args = node.args[0]
			parts = [_dict_value(args, "doctype", "doc_type"), _dict_value(args, "fieldname", "field_name"), _dict_value(args, "property"), _dict_value(args, "value")]
		else:
			pos = list(node.args) + [None] * 4
			parts = [pos[0] or kw.get("doctype"), pos[1] or kw.get("fieldname"), pos[2] or kw.get("property"), pos[3] or kw.get("value")]
		doctypes, fieldnames, props = (self._values(p, env) for p in parts[:3])
		values = self._values(parts[3], env) if parts[3] is not None else None
		if parts[1] is None:
			fieldnames = [""]
		if self.controller is None and doctypes and props and fieldnames:
			for dt in doctypes:
				for fieldname in fieldnames:
					for prop in props:
						bucket = self.setters.setdefault(setter_key(dt, fieldname, prop), set())
						bucket.update(_value_options(values, dt, doctypes))
			return
		fieldname = fieldnames[0] if fieldnames and len(fieldnames) == 1 else None
		prop = props[0] if props and len(props) == 1 else None
		if not (fieldname or prop):
			return
		via = self.controller or f"code {_short(self.path)}"
		for dt in doctypes or ["*"]:
			self.sites.append({"doctype": dt, "fieldname": fieldname or "*", "property": prop or "*", "via": via})

	def _dict(self, node: ast.Dict) -> None:
		if self.controller is not None:
			return
		# a {dt, fieldname} or {doc_type, property} dict is a declaration only when it is a record to create, never a
		# lookup filter such as frappe.db.exists("Custom Field", {"dt": …, "fieldname": …}) (N3)
		record = _dict_str(node, "doctype")
		dt, fieldname = _dict_str(node, "dt"), _dict_str(node, "fieldname")
		if dt and fieldname:
			if record == "Custom Field" or _field_def_name(node):
				self.fields.add(field_key(dt, fieldname))
			return
		doc_type, prop = _dict_str(node, "doc_type"), _dict_str(node, "property")
		if doc_type and prop:
			values = self._values(_dict_value(node, "value"), {})
			if values or (record == "Property Setter" and _dict_value(node, "value") is not None):
				bucket = self.setters.setdefault(setter_key(doc_type, _dict_str(node, "field_name"), prop), set())
				bucket.update(values or ["*"])
			return
		for key, value in zip(node.keys, node.values):
			for dt in _doctype_keys(key):
				for fieldname in self._fieldnames(value):
					self.fields.add(field_key(dt, fieldname))

	def _fieldnames(self, value) -> list[str]:
		"""Fieldnames of field definitions: `[{"fieldname": …}, dict(fieldname=…), name_of_such_list] + …`."""
		if isinstance(value, ast.BinOp):
			return self._fieldnames(value.left) + self._fieldnames(value.right)
		if isinstance(value, ast.Name):
			return self.field_names.get(value.id, [])
		if isinstance(value, ast.Dict | ast.Call):
			name = _field_def_name(value)
			return [name] if name else []
		if not isinstance(value, ast.List | ast.Tuple):
			return []
		out = []
		for e in value.elts:
			out += self._fieldnames(e) if isinstance(e, ast.Name | ast.Dict | ast.Call) else []
		return out


def _value_options(values: list[str] | None, dt: str, doctypes: list[str]) -> set[str]:
	"""Literal values the call can set ("*" when only known at run time); f-string values follow the loop's DocType."""
	if values is None:
		return {"*"}
	if len(values) == len(doctypes) and len(doctypes) > 1:
		return {values[doctypes.index(dt)]}
	return set(values)


def _literal_strings(node) -> list[str] | None:
	if isinstance(node, ast.Tuple | ast.List | ast.Set) and node.elts:
		values = [_str(e) for e in node.elts]
		return values if all(v is not None for v in values) else None
	return None


def _controller_doctype(path: str) -> str | None:
	"""`…/doctype/stock_settings/stock_settings.py` -> "Stock Settings" (its JSON name when readable)."""
	folder, name = os.path.split(path)
	parent = os.path.basename(os.path.dirname(folder))
	if parent != "doctype" or name != os.path.basename(folder) + ".py":
		return None
	try:
		with open(path[: -len(".py")] + ".json") as f:
			return json.load(f).get("name")
	except (OSError, ValueError):
		return os.path.basename(folder).replace("_", " ").title()


def _short(path: str) -> str:
	parts = path.split(os.sep)
	return "/".join(parts[-3:])


def _callee(node: ast.Call) -> str | None:
	func = node.func
	if isinstance(func, ast.Name):
		return func.id
	# frappe.make_property_setter / module.create_custom_field — not self.make_property_setter (Customize Form)
	if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id not in ("self", "cls", "cf"):
		return func.attr
	return None


def _str(node) -> str | None:
	return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _dict_value(node: ast.Dict, *names: str):
	for key, value in zip(node.keys, node.values):
		if _str(key) in names:
			return value
	return None


def _dict_str(node: ast.Dict, *names: str) -> str | None:
	value = _dict_value(node, *names)
	return _str(value) if value is not None else None


def _doctype_keys(key) -> list[str]:
	if _str(key):
		return [_str(key)]
	if isinstance(key, ast.Tuple | ast.List):
		return [s for s in (_str(e) for e in key.elts) if s]
	return []


def _field_def_name(node) -> str | None:
	"""The fieldname of `{"fieldname": "x", "fieldtype": …}` or `dict(fieldname="x", …)`; field definitions only."""
	if isinstance(node, ast.Dict):
		keys = {_str(k) for k in node.keys}
		return _dict_str(node, "fieldname") if keys & {"fieldtype", "insert_after", "label"} else None
	if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
		kw = {k.arg: _str(k.value) for k in node.keywords if k.arg}
		return kw.get("fieldname") if kw.keys() & {"fieldtype", "insert_after", "label"} else None
	return None


# ---------------------------------------------------------------- lookups


def field_apps(dt: str, fieldname: str) -> list[str]:
	return index()["fields"].get(field_key(dt, fieldname), [])


def setter_apps(doc_type: str, field_name: str | None, prop: str, value: str | None) -> list[str]:
	"""Apps whose code or fixtures set this property to this value (or to a value only known at run time)."""
	by_app = index()["setters"].get(setter_key(doc_type, field_name, prop), {})
	return sorted(app for app, values in by_app.items() if "*" in values or str(value or "") in values)


def setter_site(doc_type: str, field_name: str | None, prop: str) -> str | None:
	"""The settings screen or run-time code of a standard app that makes this setter, or None."""
	std = set(standard_apps())
	best = None
	for s in index()["sites"]:
		if s["app"] not in std:
			continue
		if s["doctype"] not in ("*", doc_type) or s["fieldname"] not in ("*", field_name or "*") or s["property"] not in ("*", prop):
			continue
		# a site that names neither the field nor a DocType-level property is too loose to attribute
		if s["fieldname"] == "*" and field_name:
			continue
		literal = sum(1 for k in ("doctype", "fieldname", "property") if s[k] != "*")
		if best is None or literal > best[0]:
			best = (literal, s["via"])
	return best[1] if best else None
