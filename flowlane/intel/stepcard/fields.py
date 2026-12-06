"""Fields of a step: the owning app's DocType JSON on disk vs the site meta (Custom Fields, Property Setters).

Each field item carries its origin (Standard / Configured / Custom), its source (JSON file:line or the Custom Field
record) and the fill flags of the site meta; each Property Setter is a change `property: <on disk> -> <on site>`.
"""

import json
import os
import re

import frappe
from frappe import scrub

from flowlane.intel.stepcard import origin
from flowlane.intel.stepcard.origin import STANDARD, compact

LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Fold", "Heading", "Image"}
TABLES = {"Table", "Table MultiSelect"}
FILL_FLAGS = (
	"reqd",
	"mandatory_depends_on",
	"depends_on",
	"default",
	"fetch_from",
	"read_only",
	"read_only_depends_on",
	"hidden",
	"permlevel",
	"in_list_view",
	"allow_on_submit",
)
OPTION_TYPES = {"Link", "Select", "Table", "Table MultiSelect", "Dynamic Link"}
FIELDNAME_LINE = re.compile(r'^\s*"fieldname":\s*"([^"]+)"', re.M)
_JSON_CACHE: dict = {}


def standard_json(doctype: str) -> dict | None:
	"""{path, app, fields: {fieldname: df}, doc, lines: {fieldname: line}} of the DocType's own JSON, or None (custom DocType)."""
	path = json_path(doctype)
	if not path:
		return None
	origin.note_file(path)
	mtime = os.path.getmtime(path)
	cached = _JSON_CACHE.get(path)
	if cached and cached[0] == mtime:
		return cached[1]
	with open(path) as f:
		text = f.read()
	doc = json.loads(text)
	lines = {}
	for match in FIELDNAME_LINE.finditer(text):
		lines.setdefault(match.group(1), text.count("\n", 0, match.start()) + 1)
	out = {
		"path": path,
		"app": origin.app_of_file(path),
		"doc": {k: v for k, v in doc.items() if k not in ("fields", "permissions")},
		"fields": {f["fieldname"]: f for f in doc.get("fields", []) if f.get("fieldname")},
		"lines": lines,
	}
	_JSON_CACHE[path] = (mtime, out)
	return out


def json_path(doctype: str) -> str | None:
	meta = frappe.get_meta(doctype)
	if meta.custom or not meta.module:
		return None
	try:
		base = frappe.get_module_path(meta.module)
	except Exception:
		return None
	path = os.path.join(base, "doctype", scrub(doctype), f"{scrub(doctype)}.json")
	return path if os.path.isfile(path) else None


def field_items(doctype: str) -> list[dict]:
	"""Header fields of the DocType, then the fields of its child tables (`table` = the child DocType)."""
	meta = frappe.get_meta(doctype)
	items = _items(doctype, None)
	for df in meta.fields:
		if df.fieldtype in TABLES and df.options and frappe.db.exists("DocType", df.options):
			items += [i for i in _items(df.options, df.fieldname) if _child_kept(i)]
	return items


def _child_kept(item: dict) -> bool:
	"""Child rows: only the columns a user fills or that differ (the grid has dozens of computed columns)."""
	return item["origin"] != STANDARD or item.get("mandatory") or item.get("in_list_view") or item.get("changes")


def _items(doctype: str, table_field: str | None) -> list[dict]:
	meta = frappe.get_meta(doctype)
	std = standard_json(doctype)
	custom = _custom_fields(doctype)
	setters = _property_setters(doctype)
	out = []
	for df in meta.fields:
		if df.fieldtype in LAYOUT or not df.fieldname:
			continue
		item = _field_item(doctype, df, std, custom.get(df.fieldname), setters.get(df.fieldname, []))
		if table_field:
			item["table"] = doctype
			item["table_field"] = table_field
		out.append(item)
	return out


def _field_item(doctype: str, df, std: dict | None, custom, setters: list) -> dict:
	base = {
		"key": f"field:{doctype}.{df.fieldname}",
		"fieldname": df.fieldname,
		"label": df.label or df.fieldname,
		"fieldtype": df.fieldtype,
		"options": (df.options or "")[:140] if df.fieldtype in OPTION_TYPES else None,
		**{flag: df.get(flag) for flag in FILL_FLAGS},
	}
	# a required field the user cannot see or edit is filled by the system, not at this step
	base["mandatory"] = bool((df.reqd or df.mandatory_depends_on) and not (df.read_only or df.hidden))
	if custom:
		base.update(origin.field_origin(doctype, df.fieldname, custom.module, bool(custom.is_system_generated)))
		base["source"] = origin.record_source("Custom Field", custom.name, custom.modified)
		base["insert_after"] = custom.insert_after
		disk = dict(custom)
	elif std and df.fieldname in std["fields"]:
		base["origin"] = STANDARD
		base["source"] = origin.file_source(std["path"], std["lines"].get(df.fieldname))
		disk = std["fields"][df.fieldname]
	else:
		base["origin"] = STANDARD
		base["source"] = {"note": "site meta"}
		disk = {}
	base["changes"] = [c for c in (_change(doctype, ps, disk.get(ps.property)) for ps in setters) if c]
	return compact(base)


def _change(doctype: str, ps, before) -> dict | None:
	"""`property: on disk -> on site`, or None for a setter that changes nothing (R56a)."""
	before_text, after_text = _text(before, ps.property_type), _text(ps.value, ps.property_type)
	if before_text == after_text:
		return None
	tag = origin.setter_origin(doctype, ps.field_name, ps.property, after_text, ps.module, bool(ps.is_system_generated), before_text)
	return {
		"property": ps.property,
		"from": before_text,
		"to": after_text,
		**tag,
		"source": origin.record_source("Property Setter", ps.name, ps.modified),
	}


def _text(value, property_type: str | None = None) -> str:
	if value is None or value == "":
		return "0" if property_type in ("Check", "Int") else ""
	if isinstance(value, bool):
		return str(int(value))
	return str(value)


def doctype_changes(doctype: str) -> list[dict]:
	"""Property Setters on the DocType itself (autoname, default print format, allow_auto_repeat, …)."""
	std = standard_json(doctype)
	disk = std["doc"] if std else {}
	rows = frappe.get_all(
		"Property Setter",
		filters={"doc_type": doctype, "doctype_or_field": "DocType"},
		fields=["name", "field_name", "property", "property_type", "value", "module", "is_system_generated", "modified"],
		order_by="property asc",
	)
	out = []
	for r in rows:
		change = _change(doctype, r, disk.get(r.property))
		if change:
			out.append({"key": f"doctype:{doctype}.{r.property}", **change})
	return out


def _custom_fields(doctype: str) -> dict:
	rows = frappe.get_all(
		"Custom Field",
		filters={"dt": doctype},
		fields=["name", "fieldname", "module", "is_system_generated", "modified", "insert_after", *FILL_FLAGS, "options", "label", "fieldtype"],
	)
	return {r.fieldname: r for r in rows}


def _property_setters(doctype: str) -> dict:
	rows = frappe.get_all(
		"Property Setter",
		filters={"doc_type": doctype, "doctype_or_field": "DocField"},
		fields=["name", "field_name", "property", "property_type", "value", "module", "is_system_generated", "modified"],
		order_by="property asc",
	)
	out: dict = {}
	for r in rows:
		out.setdefault(r.field_name, []).append(r)
	return out
