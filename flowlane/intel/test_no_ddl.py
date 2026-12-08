"""Guard (Plan 13 review I4): no test module may insert or save a Custom Field or DocType, or call
create_custom_field(s). Those run DDL, which commits on MariaDB: a killed run leaves columns and fields on the shared
site (a mandatory one blocks every save of that DocType). Use `design.testing.custom_field_row` (row only, no column) or
read an existing field instead."""

import ast
import unittest
from pathlib import Path

DDL_DOCTYPES = {"Custom Field", "DocType"}
DDL_CALLS = {"create_custom_field", "create_custom_fields"}
ROOT = Path(__file__).parent


def _ddl_doctype(node) -> str | None:
	"""`frappe.get_doc({"doctype": "Custom Field", ...})` / `frappe.new_doc("Custom Field")` -> the DocType."""
	if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr not in ("get_doc", "new_doc") or not node.args:
		return None
	arg = node.args[0]
	if isinstance(arg, ast.Constant) and arg.value in DDL_DOCTYPES:
		return arg.value
	if isinstance(arg, ast.Dict):
		for k, v in zip(arg.keys, arg.values, strict=False):
			if isinstance(k, ast.Constant) and k.value == "doctype" and isinstance(v, ast.Constant) and v.value in DDL_DOCTYPES:
				return v.value
	return None


def offences(source: str) -> list[str]:
	"""Lines of `source` that insert / save a Custom Field or DocType, or create custom fields (code, not strings)."""
	tree = ast.parse(source)
	names = {}
	for node in ast.walk(tree):
		if isinstance(node, ast.Assign) and _ddl_doctype(node.value):
			for t in node.targets:
				if isinstance(t, ast.Name):
					names[t.id] = _ddl_doctype(node.value)
	out = []
	for node in ast.walk(tree):
		if not isinstance(node, ast.Call):
			continue
		f = node.func
		if isinstance(f, ast.Attribute) and f.attr in ("insert", "save"):
			target = _ddl_doctype(f.value) or (names.get(f.value.id) if isinstance(f.value, ast.Name) else None)
			if target:
				out.append(f"line {node.lineno}: {target}.{f.attr}()")
		name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
		if name in DDL_CALLS:
			out.append(f"line {node.lineno}: {name}()")
	return out


class TestNoDdlInTests(unittest.TestCase):
	def test_detector(self):
		self.assertEqual(len(offences('frappe.get_doc({"doctype": "Custom Field", "dt": "X"}).insert()')), 1)
		self.assertEqual(len(offences('f = frappe.get_doc({"doctype": "DocType"})\nf.insert(ignore_permissions=True)')), 1)
		self.assertEqual(len(offences('create_custom_fields({"X": []})')), 1)
		self.assertEqual(offences('d = frappe.get_doc({"doctype": "Custom Field"})\nd.db_insert()'), [])  # row only
		self.assertEqual(offences('code = """frappe.get_doc({\\"doctype\\": \\"Custom Field\\"}).insert()"""'), [])  # text
		self.assertEqual(offences('frappe.get_doc({"doctype": "Print Format"}).insert()'), [])

	def test_no_test_module_runs_ddl(self):
		found = {}
		for path in sorted(ROOT.rglob("test_*.py")):
			if path.name == "test_no_ddl.py":
				continue
			hits = offences(path.read_text())
			if hits:
				found[str(path.relative_to(ROOT))] = hits
		self.assertEqual(found, {}, "tests must not run DDL: use design.testing.custom_field_row")
