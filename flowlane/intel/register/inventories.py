"""Inventories and entry forms of document sections 9 (reports, prints, notifications), 10 (integrations) and 11 (data
migration) — Plan 13 Task 4.

- §9 `output_inventory(map)` is AUTO and read-only: the reports, print formats, notifications and dashboard charts of
  the design's step DocTypes, each Standard / Configured / Custom (step-card origin, R56), merged with what the design
  decided (`Intel Output Item`: Use / Not used / New / Change; New and Change need a requirement).
- §10 `Intel Integration` rows (`<CLIENT>-<CYCLE>-I<nn>`, never reused), prefilled from the Webhooks of the step
  DocTypes (host only, R63). A row linked to a requirement should have an I1 / I2 gap element (a warning, not a block).
- §11 `Intel Migration Entity` rows per design, drafted from the catalog's templates, each with an AUTO column template
  derived from the DocType's meta (`migration_template`, labels as Data Import writes them); D2 needs a requirement.
Stage B (schema 5) signs the business fields of all three (R94 of the plan); `template_json` and origins stay builder-side.
"""

import csv
import io
import json

import frappe
from frappe.model import display_fieldtypes, no_value_fields, table_fields
from frappe.model.naming import getseries

from flowlane.intel.design.guard import intel_write

OUTPUT = "Intel Output Item"
INTEGRATION = "Intel Integration"
ENTITY = "Intel Migration Entity"
TEMPLATE = "Intel Migration Entity Template"
OUTPUT_TYPES = ("Report", "Print Format", "Notification", "Dashboard", "Email Template")
NEEDS_REQUIREMENT = ("New", "Change")
INTEGRATION_FIX_TYPES = ("I1", "I2", "M1")  # M1: an installed app that does the exchange (e.g. e-invoice via india_compliance)
LINK_TYPES = ("Link", "Dynamic Link")


# ---------------------------------------------------------------- shared


def _steps(map: str) -> list:
	return frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["erpnext_doctype", "intel_step_code"], order_by="intel_step_code asc")


def step_doctypes(map: str) -> dict:
	"""DocType -> first step code of the design (manual steps without a site DocType are left out)."""
	out = {}
	for s in _steps(map):
		if s.erpnext_doctype and s.erpnext_doctype not in out and frappe.db.exists("DocType", s.erpnext_doctype):
			out[s.erpnext_doctype] = s.intel_step_code
	return out


def _cycle(map: str) -> str:
	return frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")


def _check_requirement(doc) -> None:
	if doc.requirement and frappe.db.get_value("Intel Requirement", doc.requirement, "process_map") != doc.process_map:
		frappe.throw(frappe._("Requirement {0} belongs to another design").format(doc.requirement))


def _immutable(doc, fields: tuple) -> None:
	before = doc.get_doc_before_save()
	for f in fields:
		if before and before.get(f) != doc.get(f):
			frappe.throw(frappe._("{0} never changes").format(doc.meta.get_label(f)))


# ---------------------------------------------------------------- §9 outputs


def output_inventory(map: str) -> list[dict]:
	"""AUTO: every report, print format, notification and dashboard chart of the step DocTypes, merged with the design's
	choices; choices for outputs the site does not have (New) follow."""
	saved = {(r.output_type, r.ref_name): r for r in frappe.get_all(OUTPUT, filters={"process_map": map}, fields=["name", "output_type", "ref_name", "use", "requirement", "notes", "step_code", "standard", "origin", "ref_doctype"])}
	rows = []
	for doctype, code in step_doctypes(map).items():
		for found in _site_outputs(doctype):
			choice = saved.pop((found["output_type"], found["ref_name"]), None)
			rows.append(_merge({**found, "ref_doctype": doctype, "step_code": code, "on_site": True}, choice))
	for choice in saved.values():
		rows.append(_merge({"output_type": choice.output_type, "ref_name": choice.ref_name, "ref_doctype": choice.ref_doctype, "step_code": choice.step_code, "standard": bool(choice.standard), "origin": choice.origin, "on_site": False}, choice))
	order = {t: i for i, t in enumerate(OUTPUT_TYPES)}
	return sorted(rows, key=lambda r: (order.get(r["output_type"], 9), r.get("step_code") or "~", r["ref_name"]))


def _merge(row: dict, choice) -> dict:
	return {
		**row,
		"item": choice.name if choice else None,
		"use": choice.use if choice else None,
		"requirement": choice.requirement if choice else None,
		"notes": choice.notes if choice else None,
		"step_code": (choice.step_code if choice and choice.step_code else row.get("step_code")),
	}


def _site_outputs(doctype: str) -> list[dict]:
	"""Reports (Report.ref_doctype), print formats and notifications (the step card's, with their origin) and
	dashboard charts (Dashboard Chart.document_type) of one DocType."""
	from flowlane.intel.stepcard import card, origin

	out = []
	for r in frappe.get_all("Report", filters={"ref_doctype": doctype, "disabled": 0}, fields=["name", "is_standard", "module", "report_type"], order_by="name asc"):
		standard = r.is_standard == "Yes"
		out.append({"output_type": "Report", "ref_name": r.name, "standard": standard, "origin": origin.record_tag(r.module, standard), "kind": r.report_type})
	try:
		built = card.get_card(doctype)
	except Exception:
		frappe.log_error(title=f"Intel output inventory: no step card for {doctype}")
		built = {}
	for p in built.get("print_formats") or []:
		out.append({"output_type": "Print Format", "ref_name": p["name"], "standard": p.get("origin") == "Standard", "origin": p.get("origin"), "kind": p.get("type"), "disabled": bool(p.get("disabled")), "default": bool(p.get("default"))})
	for n in built.get("notifications") or []:
		out.append({"output_type": "Notification", "ref_name": n["name"], "standard": n.get("origin") == "Standard", "origin": n.get("origin"), "kind": n.get("channel"), "disabled": bool(n.get("disabled"))})
	if frappe.db.exists("DocType", "Dashboard Chart"):
		for c in frappe.get_all("Dashboard Chart", filters={"document_type": doctype}, fields=["name", "is_standard", "module", "chart_type"], order_by="name asc"):
			out.append({"output_type": "Dashboard", "ref_name": c.name, "standard": bool(c.is_standard), "origin": origin.record_tag(c.module, bool(c.is_standard)), "kind": c.chart_type})
	return out


def draft_outputs(map: str) -> int:
	"""Standard outputs of the inventory become `Use` choices (idempotent); Configured and Custom ones wait for the
	consultant (keep, drop or change)."""
	made = 0
	with intel_write():
		for row in output_inventory(map):
			if row["item"] or not row.get("standard") or not row.get("on_site"):
				continue
			frappe.get_doc({"doctype": OUTPUT, "process_map": map, "output_type": row["output_type"], "ref_name": row["ref_name"], "use": "Use", "step_code": row.get("step_code")}).insert(ignore_permissions=True)
			made += 1
	return made


def _check_step_code(doc) -> None:
	"""A step code is signed in stage B: it must be one of the design's steps (M4)."""
	if doc.get("step_code") and not frappe.db.exists("Flowlane Map Step", {"process_map": doc.process_map, "intel_step_code": doc.step_code}):
		frappe.throw(frappe._("{0} is not a step of this design").format(doc.step_code))


def validate_output(doc) -> None:
	_immutable(doc, ("process_map", "output_type", "ref_name"))
	_check_step_code(doc)
	if doc.use in NEEDS_REQUIREMENT and not doc.requirement:
		frappe.throw(frappe._("A {0} output needs a requirement (the gap it answers)").format(doc.use.lower()))
	_check_requirement(doc)
	if frappe.db.exists(OUTPUT, {"process_map": doc.process_map, "output_type": doc.output_type, "ref_name": doc.ref_name, "name": ["!=", doc.name]}):
		frappe.throw(frappe._("{0} {1} is already in this design's outputs").format(doc.output_type, doc.ref_name))
	found = None  # AUTO: the record on the site decides standard / origin, never the caller
	steps = step_doctypes(doc.process_map)
	for doctype in steps:
		found = next((o for o in _site_outputs(doctype) if (o["output_type"], o["ref_name"]) == (doc.output_type, doc.ref_name)), None)
		if found:
			doc.ref_doctype = doctype
			doc.step_code = doc.step_code or steps[doctype]
			break
	doc.standard = int(bool(found and found.get("standard")))
	doc.origin = found.get("origin") if found else None
	if not found and doc.use in ("Use", "Not used"):
		frappe.throw(frappe._("{0} {1} is not on this site: record it as New").format(doc.output_type, doc.ref_name))


# ---------------------------------------------------------------- §10 integrations


def name_integration(doc) -> None:
	from flowlane.intel.register import ids

	m = frappe.db.get_value("Flowlane Process Map", doc.process_map, ["intel_cycle", "intel_company"], as_dict=True)
	if not m or not m.intel_cycle:
		frappe.throw(frappe._("{0} is not a Process Intel design").format(doc.process_map))
	prefix = f"{ids.client_code(m.intel_company)}-{m.intel_cycle}-I"
	doc.int_id = prefix + getseries(prefix, 2)  # never supplied by a caller, never handed out twice
	doc.name = doc.int_id


def validate_integration(doc) -> None:
	_immutable(doc, ("int_id", "process_map", "source_ref"))
	_check_requirement(doc)
	_check_step_code(doc)
	if doc.direction not in ("Inbound", "Outbound", "Both"):
		frappe.throw(frappe._("Direction must be Inbound, Outbound or Both"))
	before = doc.get_doc_before_save()
	if before:  # the host was read when the row was recorded; a webhook renamed or deleted later never blocks a save (N1)
		doc.source_host = before.source_host
		return
	doc.source_host = None
	if doc.source_ref:  # AUTO: only a webhook of the design's steps; its host stays builder-side (I2)
		found = next((f for f in _webhooks(doc.process_map) if f["source_ref"] == doc.source_ref), None)
		if not found:
			frappe.throw(frappe._("{0} is not a webhook of this design's steps").format(doc.source_ref))
		doc.source_host = found["host"]


def trash_integration(doc) -> None:
	if not frappe.flags.get("intel_register_purge"):
		frappe.throw(frappe._("An integration is never deleted (its ID is never reused): set its status to Dropped"))


def integration_warnings(doc) -> list[str]:
	"""A row linked to a requirement should have a live gap element of fix type I1, I2 or M1 (warning, never a block)."""
	if not doc.get("requirement"):
		return []
	types = frappe.get_all("Intel Gap", filters={"requirement": doc.get("requirement"), "status": ["!=", "Withdrawn"]}, pluck="fix_type")
	if any(t in INTEGRATION_FIX_TYPES for t in types):
		return []
	return [frappe._("{0} has no I1 / I2 / M1 gap element: an integration usually needs one").format(doc.get("requirement"))]


EVENT_WORDS = {
	"after_insert": "created",
	"on_update": "saved",
	"on_submit": "submitted",
	"on_cancel": "cancelled",
	"on_trash": "deleted",
	"on_update_after_submit": "updated after submission",
	"on_change": "changed",
}
WEBHOOK_SYSTEM = "External system (webhook)"  # the consultant names the business system


def _webhooks(map: str) -> list[dict]:
	from flowlane.intel.stepcard import card

	out = []
	for doctype, code in step_doctypes(map).items():
		try:
			hooks = card.get_card(doctype).get("webhooks") or []
		except Exception:
			continue
		for w in hooks:
			article = "an" if doctype[:1].lower() in "aeiou" else "a"
			out.append(
				{
					"source_ref": f"Webhook {w['name']}",
					"direction": "Outbound",
					"system": WEBHOOK_SYSTEM,
					"trigger": f"When {article} {doctype} is {EVENT_WORDS.get(w.get('event'), 'changed')}",
					"payload": doctype,
					"step_code": code,
					"disabled": bool(w.get("disabled")),
					"host": (w.get("target") or "").split(" ", 1)[-1],
				}
			)
	return out


def webhook_integrations(map: str) -> list[dict]:
	"""AUTO prefill for builder roles: the Webhooks of the step DocTypes as outbound integrations, worded for the client
	(the system is a neutral placeholder the consultant renames; the host is shown here and kept builder-side, R140 / I2)."""
	have = set(frappe.get_all(INTEGRATION, filters={"process_map": map, "source_ref": ["is", "set"]}, pluck="source_ref"))
	return [{**f, "recorded": f["source_ref"] in have} for f in _webhooks(map)]


# ---------------------------------------------------------------- §11 data migration


def migration_template(doctype: str) -> dict:
	"""Columns a user fills to import `doctype` (pure over the meta): mandatory first, then links (target DocType in
	`options`), then the other data fields; layout, read-only without a default, virtual and hidden-not-mandatory fields
	are left out; child tables are listed apart. Labels are Data Import's header labels; `origin` is the step card's
	(Standard / Configured / Custom)."""
	from flowlane.intel.stepcard import fields as card_fields

	meta = frappe.get_meta(doctype)
	origins = {i["fieldname"]: i.get("origin") for i in card_fields.field_items(doctype) if not i.get("table")}
	columns, child_tables = _columns(meta.fields, origins), {}
	for df in meta.fields:
		if df.fieldtype in table_fields and df.options and frappe.db.exists("DocType", df.options) and not (df.hidden and not df.reqd) and not df.is_virtual:
			child_origins = {i["fieldname"]: i.get("origin") for i in card_fields._items(df.options, df.fieldname)}
			child_tables[df.fieldname] = {
				"doctype": df.options,
				"label": df.label or df.fieldname,
				"reqd": bool(df.reqd),
				"columns": _columns(frappe.get_meta(df.options).fields, child_origins, table=df),
			}
	return {"doctype": doctype, "columns": columns, "child_tables": child_tables}


def _columns(fields: list, origins: dict, table=None) -> list[dict]:
	kept = []
	for df in fields:
		if not df.fieldname or df.fieldtype in display_fieldtypes or df.fieldtype in no_value_fields or df.fieldtype in table_fields:
			continue
		if df.is_virtual or (df.read_only and df.default in (None, "")) or (df.hidden and not df.reqd):
			continue
		kept.append(df)
	rank = lambda df: 0 if df.reqd else 1 if df.fieldtype in LINK_TYPES else 2  # noqa: E731
	out, seen = [], set()
	for df in sorted(kept, key=rank):  # sorted() is stable: meta order within each group
		label = df.label or df.fieldname
		header = f"{label} ({table.label or table.fieldname})" if table else label
		if header in seen:  # as Data Import: a repeated label falls back to the field name
			header = f"{table.fieldname}.{df.fieldname}" if table else df.fieldname
		seen.add(header)
		out.append(
			{
				"fieldname": df.fieldname,
				"label": header,
				"fieldtype": df.fieldtype,
				"reqd": bool(df.reqd),
				"options": df.options if df.fieldtype in LINK_TYPES or df.fieldtype == "Select" else None,
				"origin": origins.get(df.fieldname) or "Standard",
			}
		)
	return out


def template_csv(doctype: str) -> str:
	"""One header row as Data Import reads it: the columns, then each child table's columns."""
	t = migration_template(doctype)
	header = [c["label"] for c in t["columns"]] + [c["label"] for table in t["child_tables"].values() for c in table["columns"]]
	buf = io.StringIO()
	csv.writer(buf).writerow(header)
	return buf.getvalue()


def _templates(cycle: str) -> list:
	return frappe.get_all(TEMPLATE, filters={"cycle": cycle, "retired": 0}, fields=["name", "entity", "label", "sequence", "why", "default_method"], order_by="sequence asc")


def draft_migration(map: str) -> int:
	"""The cycle's catalog entities become the design's migration rows with their AUTO template (idempotent by entity)."""
	have = set(frappe.get_all(ENTITY, filters={"process_map": map}, pluck="entity"))
	made = 0
	with intel_write():
		for t in _templates(_cycle(map)):
			if t.entity in have or not frappe.db.exists("DocType", t.entity):
				continue
			frappe.get_doc({"doctype": ENTITY, "process_map": map, "entity": t.entity, "label": t.label, "sequence": t.sequence, "method": t.default_method or "D1"}).insert(ignore_permissions=True)
			made += 1
	return made


def validate_migration(doc) -> None:
	_immutable(doc, ("process_map", "entity"))
	if doc.method == "D2" and not doc.requirement:
		frappe.throw(frappe._("A scripted transform (D2) needs a requirement"))
	_check_requirement(doc)
	if frappe.db.exists(ENTITY, {"process_map": doc.process_map, "entity": doc.entity, "name": ["!=", doc.name]}):
		frappe.throw(frappe._("{0} is already in this design's migration plan").format(doc.entity))
	if (doc.volume or 0) < 0:
		frappe.throw(frappe._("Volume cannot be negative"))
	doc.template_json = json.dumps(migration_template(doc.entity))  # AUTO: always the site's current meta


def load_templates(rows: list[dict], version: str) -> dict:
	"""Catalog entities per cycle, each checked to be a DocType of the site (skipped with a note otherwise); entities a
	cycle's seed no longer lists are retired."""
	out = {"count": 0, "skipped": []}
	seen, cycles = set(), set()
	for seq, row in enumerate(rows, 1):
		cycles.add(row["cycle"])
		if not frappe.db.exists("DocType", row["entity"]):
			out["skipped"].append(f"Migration entity {row['entity']} is not a DocType on this site: skipped")
			continue
		name = f"{row['cycle']}-{row['entity']}"
		values = {"cycle": row["cycle"], "entity": row["entity"], "label": row.get("label") or row["entity"], "sequence": row.get("sequence") or seq, "why": row.get("why"), "default_method": row.get("default_method") or "D1", "catalog_version": version, "retired": 0}
		if frappe.db.exists(TEMPLATE, name):
			doc = frappe.get_doc(TEMPLATE, name)
			before = {k: doc.get(k) for k in values}
			doc.update(values)
			if before != {k: doc.get(k) for k in values}:
				doc.save(ignore_permissions=True)
		else:
			frappe.get_doc({"doctype": TEMPLATE, **values}).insert(ignore_permissions=True)
		seen.add(name)
		out["count"] += 1
	for name in frappe.get_all(TEMPLATE, filters={"cycle": ["in", list(cycles) or [""]], "retired": 0}, pluck="name"):
		if name not in seen:
			frappe.db.set_value(TEMPLATE, name, "retired", 1, update_modified=False)
	return out


def load_seed(seed: dict) -> dict:
	from flowlane.intel.catalog.onebook import rows_of

	rows = [{**r, "cycle": c} for c in seed["cycles"] for r in rows_of(f"migration_{c.lower()}.json")]
	return load_templates(rows, seed["version"])


# ---------------------------------------------------------------- stage B rows (schema 5, business fields only)


def snapshot_outputs(map: str) -> list[dict]:
	rows = frappe.get_all(OUTPUT, filters={"process_map": map}, fields=["output_type", "ref_name", "use", "step_code", "requirement"])
	return [{"output_type": r.output_type, "ref_name": r.ref_name, "use": r.use, "step_code": r.step_code, "req_id": r.requirement} for r in rows]


def snapshot_integrations(map: str) -> list[dict]:
	rows = frappe.get_all(INTEGRATION, filters={"process_map": map}, fields=["int_id", "direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_name", "requirement", "status"])
	return [{**{k: r.get(k) for k in ("int_id", "direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_name", "status")}, "req_id": r.requirement} for r in rows]


def snapshot_migration(map: str) -> list[dict]:
	rows = frappe.get_all(ENTITY, filters={"process_map": map}, fields=["entity", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method", "requirement"])
	return [{**{k: r.get(k) for k in ("entity", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method")}, "req_id": r.requirement} for r in rows]
