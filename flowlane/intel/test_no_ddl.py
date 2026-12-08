"""Guard (Plan 13 review I4, N-m5): no test module of the app may run DDL. DDL commits on MariaDB: a killed run leaves
columns, fields or tables on the shared site (a mandatory one blocks every save of that DocType). Caught, in code (not
strings): inserting / saving a Custom Field or DocType (dict, keyword or a name held in a variable), deleting a DocType
or Custom Field, a Property Setter on `fieldtype` / `length`, `create_custom_field(s)`, `frappe.db.sql_ddl` /
`add_column` / `add_index` / `add_unique` / `change_column_type`, and `frappe.db.sql("alter|create|drop|truncate …")`.
Use `design.testing.custom_field_row` (row only, no column) or read an existing field instead."""

import ast
import re
import unittest
from pathlib import Path

DDL_DOCTYPES = {"Custom Field", "DocType"}
DDL_CALLS = {"create_custom_field", "create_custom_fields", "sql_ddl", "add_column", "add_index", "add_unique", "change_column_type", "drop_column"}
DDL_PROPERTIES = {"fieldtype", "length"}
DDL_SQL = re.compile(r"^\s*(alter|create|drop|truncate|rename)\s", re.IGNORECASE)
APP = Path(__file__).resolve().parents[1]  # the flowlane package: every test module of the app


class _Scan:
	def __init__(self, tree):
		self.tree = tree
		self.names = {}  # variable -> constant string ("Custom Field")
		for node in ast.walk(tree):
			if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
				for t in node.targets:
					if isinstance(t, ast.Name):
						self.names[t.id] = node.value.value

	def const(self, node):
		if isinstance(node, ast.Constant) and isinstance(node.value, str):
			return node.value
		if isinstance(node, ast.Name):
			return self.names.get(node.id)
		return None

	def built(self, node) -> tuple[str | None, dict]:
		"""`frappe.get_doc({...})` / `get_doc(doctype=…)` / `new_doc("…")` -> (DocType, constant fields)."""
		if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute | ast.Name):
			return None, {}
		name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
		if name not in ("get_doc", "new_doc"):
			return None, {}
		fields = {k.arg: self.const(k.value) for k in node.keywords if k.arg}
		if node.args:
			arg = node.args[0]
			if isinstance(arg, ast.Dict):
				fields |= {self.const(k): self.const(v) for k, v in zip(arg.keys, arg.values, strict=False) if k is not None}
			elif self.const(arg):
				fields["doctype"] = self.const(arg)
		return fields.get("doctype"), fields

	def offences(self) -> list[str]:
		docs = {}
		for node in ast.walk(self.tree):
			if isinstance(node, ast.Assign):
				dt, fields = self.built(node.value)
				if dt:
					for t in node.targets:
						if isinstance(t, ast.Name):
							docs[t.id] = (dt, fields)
		out = []
		for node in ast.walk(self.tree):
			if not isinstance(node, ast.Call):
				continue
			f = node.func
			name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
			if isinstance(f, ast.Attribute) and name in ("insert", "save"):
				dt, fields = self.built(f.value)
				if not dt and isinstance(f.value, ast.Name):
					dt, fields = docs.get(f.value.id, (None, {}))
				if dt in DDL_DOCTYPES or (dt == "Property Setter" and fields.get("property") in DDL_PROPERTIES):
					out.append(f"line {node.lineno}: {dt}.{name}()")
			if name in DDL_CALLS:
				out.append(f"line {node.lineno}: {name}()")
			if name == "delete_doc" and node.args and self.const(node.args[0]) in DDL_DOCTYPES:
				out.append(f"line {node.lineno}: delete_doc({self.const(node.args[0])!r})")
			if name == "make_property_setter":
				values = [self.const(a) for a in node.args] + [self.const(k.value) for k in node.keywords]
				if node.args and isinstance(node.args[0], ast.Dict):
					values += [self.const(v) for v in node.args[0].values]
				if DDL_PROPERTIES & set(values):
					out.append(f"line {node.lineno}: make_property_setter(fieldtype/length)")
			if name == "sql" and node.args:
				arg = node.args[0]
				text = self.const(arg) or (self.const(arg.values[0]) if isinstance(arg, ast.JoinedStr) and arg.values else None)
				if text and DDL_SQL.match(text):
					out.append(f"line {node.lineno}: sql({text.split()[0]} …)")
		return out


def offences(source: str) -> list[str]:
	"""Lines of `source` that run DDL (code, not strings)."""
	return _Scan(ast.parse(source)).offences()


class TestNoDdlInTests(unittest.TestCase):
	def test_detector(self):
		def hit(code):
			return len(offences(code))

		self.assertEqual(hit('frappe.get_doc({"doctype": "Custom Field", "dt": "X"}).insert()'), 1)
		self.assertEqual(hit('f = frappe.get_doc({"doctype": "DocType"})\nf.insert(ignore_permissions=True)'), 1)
		self.assertEqual(hit('frappe.get_doc(doctype="Custom Field", dt="X").insert()'), 1)
		self.assertEqual(hit('CF = "Custom Field"\nfrappe.get_doc({"doctype": CF}).save()'), 1)
		self.assertEqual(hit('d = frappe.new_doc("Custom Field")\nd.insert()'), 1)
		self.assertEqual(hit('create_custom_fields({"X": []})'), 1)
		self.assertEqual(hit('frappe.db.sql_ddl("x")\nfrappe.db.add_index("X", ["a"])\nfrappe.db.add_column("X", "a", "int")'), 3)
		self.assertEqual(hit('frappe.db.sql("ALTER TABLE `tabX` add column a int")\nfrappe.db.sql(f"drop table {t}")'), 2)
		self.assertEqual(hit('frappe.delete_doc("DocType", "X")\nfrappe.delete_doc("Custom Field", "X-a")'), 2)
		self.assertEqual(hit('frappe.get_doc({"doctype": "Property Setter", "property": "fieldtype"}).insert()'), 1)
		self.assertEqual(hit('make_property_setter("X", "a", "length", 20, "Int")'), 1)
		# not DDL
		self.assertEqual(hit('d = frappe.get_doc({"doctype": "Custom Field"})\nd.db_insert()'), 0)  # row only
		self.assertEqual(hit('code = """frappe.get_doc({\\"doctype\\": \\"Custom Field\\"}).insert()"""'), 0)  # text
		self.assertEqual(hit('frappe.get_doc({"doctype": "Print Format"}).insert()'), 0)
		self.assertEqual(hit('frappe.get_doc({"doctype": "Property Setter", "property": "reqd"}).insert()'), 0)
		self.assertEqual(hit('frappe.db.sql("select 1")\nfrappe.delete_doc("Webhook", "x")'), 0)

	def test_no_test_module_runs_ddl(self):
		paths = [p for p in sorted(APP.rglob("test_*.py")) if "node_modules" not in p.parts and p.name != "test_no_ddl.py"]
		self.assertGreater(len(paths), 70)
		found = {}
		for path in paths:
			hits = offences(path.read_text())
			if hits:
				found[str(path.relative_to(APP))] = hits
		self.assertEqual(found, {}, "tests must not run DDL: use design.testing.custom_field_row")
