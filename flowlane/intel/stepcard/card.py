"""Step card assembly (roadmap §4.8): one card per DocType, cached under a configuration stamp (R55), shown per node
(sub-type and status nodes get `focus` and item `scope`, R60) and frozen into signed packs (R59)."""

import copy
import hashlib
import os
import re

import frappe

from flowlane.intel import nodes
from flowlane.intel.extract import hooks
from flowlane.intel.graph import site_config
from flowlane.intel.stepcard import config, fields, jsscan, origin, pyrules
from flowlane.intel.stepcard.origin import CONFIGURED, STANDARD, compact

CARD_SCHEMA = 1
CACHE_TTL = 24 * 3600
# (config DocType, field naming the step's DocType) — their count and last change make up the cache stamp
STAMP_SOURCES = (
	("Custom Field", "dt"),
	("Property Setter", "doc_type"),
	("Client Script", "dt"),
	("Notification", "document_type"),
	("Assignment Rule", "document_type"),
	("Print Format", "doc_type"),
	("Webhook", "webhook_doctype"),
	("Workflow", "document_type"),
	("Document Naming Rule", "document_type"),
	("Custom DocPerm", "parent"),
	("Auto Repeat", "reference_doctype"),
)
STAMP_GLOBAL = ("Server Script", "User Permission", "Accounting Dimension", "Intel Extractor Run")
SCOPE_FIELDS = ("condition", "depends_on", "mandatory_depends_on", "read_only_depends_on", "value", "plain")
LIST_SECTIONS = (
	"fields",
	"rules",
	"buttons",
	"dynamic",
	"created",
	"notifications",
	"assignments",
	"webhooks",
	"print_formats",
	"user_permissions",
	"dimensions",
	"handlers",
	"hooks",
)


# ---------------------------------------------------------------- card per DocType


def get_card(doctype: str) -> dict:
	key = f"intel_step_card|{doctype}|{stamp(doctype)}"
	card = frappe.cache.get_value(key)
	if card is None:
		card = build_card(doctype)
		frappe.cache.set_value(key, card, expires_in_sec=CACHE_TTL)
	return card


def stamp(doctype: str) -> str:
	"""Changes whenever a record the card reads is added, edited or deleted, or the DocType's code files change."""
	doctypes = [doctype, *_child_doctypes(doctype)]
	parts = [str(frappe.db.get_value("DocType", doctype, "modified"))]
	for dt, field in STAMP_SOURCES:
		parts.append(_count_max(dt, {field: ["in", doctypes]}))
	parts += [_count_max(dt, {}) for dt in STAMP_GLOBAL]
	path = fields.json_path(doctype)
	if path:
		for ext in (".json", ".py", ".js"):
			code = path[: -len(".json")] + ext
			parts.append(str(os.path.getmtime(code)) if os.path.isfile(code) else "-")
	return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def _count_max(doctype: str, filters: dict) -> str:
	if not frappe.db.exists("DocType", doctype):
		return "-"
	row = frappe.get_all(doctype, filters=filters, fields=[{"COUNT": "*", "as": "n"}, {"MAX": "modified", "as": "m"}])
	return f"{row[0].n}:{row[0].m}" if row else "0"


def _child_doctypes(doctype: str) -> list[str]:
	return [df.options for df in frappe.get_meta(doctype).get_table_fields() if df.options]


def build_card(doctype: str) -> dict:
	meta = frappe.get_meta(doctype)
	path = fields.json_path(doctype)
	changes = fields.doctype_changes(doctype)
	dims = config.dimensions(doctype)
	restricted = config.user_permission_fields(doctype)
	field_list = _mark_fields(fields.field_items(doctype), dims, restricted)
	js = jsscan.js_items(doctype, path)
	server = pyrules.server_script_items(doctype)
	card = {
		"doctype": doctype,
		"card_schema": CARD_SCHEMA,
		"submittable": bool(meta.is_submittable),
		"who": {"perms": config.perms(doctype), "workflow": config.workflow(doctype)},
		"fields": field_list,
		"naming": config.naming(doctype, changes),
		"doctype_changes": changes,
		"dynamic": js["dynamic"],
		"user_permissions": restricted,
		"dimensions": dims,
		"rules": pyrules.controller_rules(doctype, path) + pyrules.hook_rules(doctype) + server["rules"] + js["rules"],
		"buttons": js["buttons"],
		"created": server["created"] + _code_created(doctype),
		"notifications": config.notifications(doctype),
		"assignments": config.assignment_rules(doctype),
		"auto_repeat": config.auto_repeat(doctype, changes),
		"webhooks": config.webhooks(doctype),
		"print_formats": config.print_formats(doctype),
		"handlers": js["handlers"],
		"hooks": _hooks(doctype),
		"scripts": {"client": js["scripts"], "server": server["scripts"]},
		"notes": js["notes"] + _server_script_note(server["scripts"]),
	}
	card["customisations"] = customisations(card)
	return card


def _mark_fields(items: list[dict], dims: list[dict], restricted: list[dict]) -> list[dict]:
	"""A field an Accounting Dimension created is Configured by that dimension (the Custom Field itself is system
	generated); a field restricted by User Permissions says so."""
	dim_by_field = {d["fieldname"]: d for d in dims}
	restricted_fields = {r["fieldname"] for r in restricted}
	for item in items:
		dim = dim_by_field.get(item["fieldname"])
		if dim and item["origin"] == STANDARD and item.get("source", {}).get("doctype") == "Custom Field":
			item["origin"] = CONFIGURED
			item["via"] = f"Accounting Dimension {dim['name']}"
		if not item.get("table") and item["fieldname"] in restricted_fields:
			item["restricted"] = True
	return items


def _code_created(doctype: str) -> list[dict]:
	"""Documents this step's code builds by hand (Plan 7 Code transitions from it)."""
	rows = frappe.get_all(
		"Intel Transition",
		filters={"active": 1, "kind": "Code", "from_doctype": doctype},
		fields=["name", "to_doctype", "method", "inferred_via", "is_custom_app", "app", "source_file", "source_line"],
		order_by="to_doctype asc",
	)
	return [
		compact(
			{
				"key": f"created:{r.name}",
				"to_doctype": r.to_doctype,
				"via": r.inferred_via,
				"transition": r.name,
				"origin": origin.app_tag(r.app),
				"source": origin.file_source(r.source_file, r.source_line) if r.source_file else {"note": r.method},
			}
		)
		for r in rows
	]


def _hooks(doctype: str) -> list[dict]:
	out = [
		{
			"key": f"hook:{t.event}:{t.dotted_path}",
			"event": t.event,
			"handler": t.dotted_path,
			"origin": origin.app_tag(t.app),
			"source": {"note": f"hooks.py of {t.app}"},
		}
		for t in hooks.handler_targets()
		if t.doctype == doctype
	]
	override = hooks.doctype_overrides().get(doctype)
	if override:
		app = override.split(".", 1)[0]
		out.append(
			{
				"key": f"override:{override}",
				"event": "override_doctype_class",
				"handler": override,
				"origin": origin.app_tag(app),
				"source": {"note": f"hooks.py of {app}"},
			}
		)
	return out


def _server_script_note(scripts: list) -> list[str]:
	from frappe.utils.safe_exec import is_safe_exec_enabled

	out = []
	if scripts and not is_safe_exec_enabled():
		out.append("Server Scripts are disabled on this bench (server_script_enabled is off): the scripts listed do not run.")
	off = [s["name"] for s in scripts if s.get("disabled")]
	if off:
		out.append(f"Disabled Server Script(s), listed but not running: {', '.join(off)}.")
	return out


def customisations(card: dict) -> list[dict]:
	"""Every non-Standard item of the card in one list (the fit-gap view): kind, label, origin, source."""
	out = []

	def add(kind, item, label):
		if item and item.get("origin") not in (None, STANDARD):
			out.append(compact({"key": item.get("key"), "kind": kind, "label": label, "origin": item["origin"], "source": item.get("source")}))

	for f in card["fields"]:
		add("Custom Field", f, _field_label(f))
		for c in f.get("changes", []):
			add("Property Setter", {**c, "key": f"{f['key']}:{c['property']}"}, f"{_field_label(f)}: {c['property']} {c['from'] or '∅'} → {c['to'] or '∅'}")
	for c in card["doctype_changes"]:
		add("Property Setter", c, f"{card['doctype']}: {c['property']} {c['from'] or '∅'} → {c['to'] or '∅'}")
	add("Workflow", card["who"]["workflow"], (card["who"]["workflow"] or {}).get("name"))
	if card["who"]["perms"]["custom"]:
		out.append({"key": "perms:custom", "kind": "Custom DocPerm", "label": "Permissions customised", "origin": CONFIGURED})
	for r in card["rules"]:
		add(f"Rule ({r['kind']})", r, r.get("message") or r.get("condition"))
	for b in card["buttons"]:
		add("Button", b, f"{b['label']}" + (f" ({b['group']})" if b.get("group") else ""))
	for d in card["dynamic"]:
		add("Field rule (JS)", d, f"{d['action']} {', '.join(d['fields'])}")
	for s in card["scripts"]["client"]:
		add("Client Script", s, s["name"])
	for s in card["scripts"]["server"]:
		add("Server Script", s, f"{s['name']} ({s['event']})" + (" — disabled" if s.get("disabled") else ""))
	for kind, section, attr in (
		("Notification", "notifications", "name"),
		("Assignment Rule", "assignments", "name"),
		("Webhook", "webhooks", "name"),
		("Print Format", "print_formats", "name"),
		("User Permission", "user_permissions", "fieldname"),
		("Accounting Dimension", "dimensions", "name"),
		("Hook", "hooks", "handler"),
		("Created by code", "created", "to_doctype"),
	):
		for item in card[section]:
			add(kind, item, item.get(attr))
	for rule in card["naming"].get("rules", []):
		add("Naming Rule", rule, rule.get("prefix"))
	return out


def _field_label(f: dict) -> str:
	return f"{f['table']}.{f['fieldname']}" if f.get("table") else f["fieldname"]


# ---------------------------------------------------------------- card per node


def node_card(cycle: str, node: str) -> dict:
	doctype, value = nodes.split(node)
	if not frappe.db.exists("DocType", doctype):
		frappe.throw(frappe._("{0} is not a DocType on this site").format(doctype))
	card = copy.deepcopy(get_card(doctype))
	card["node"] = node
	hint = frappe.db.get_value("Intel Cycle Member", {"parent": cycle, "member_doctype": doctype}, "default_lane_hint")
	lane = site_config.lane_for(doctype, hint)
	card["who"].update(lane=lane["lane"], roles=lane["roles"], lane_source=lane["source"])
	if value:
		field, values = nodes.discriminator(cycle, doctype)
		card["focus"] = {"field": field, "value": value}
		_scope_items(card, value, [v for v in values or [] if v != value])
	return card


def _scope_items(card: dict, value: str, siblings: list[str]) -> None:
	"""Tag items whose condition names this node's value (`this`) or only a sibling's (`other`)."""
	for section in LIST_SECTIONS:
		for item in card.get(section) or []:
			text = " ".join(str(item.get(k) or "") for k in SCOPE_FIELDS)
			if not text.strip():
				continue
			named = _mentioned(text, [value, *siblings])
			if value in named:
				item["scope"] = "this"
			elif named:
				item["scope"] = "other"


def _mentioned(text: str, values: list[str]) -> set[str]:
	"""Values named in the text; longer values first, so "Material Transfer for Manufacture" is not also "Material Transfer"."""
	found = set()
	for value in sorted(values, key=len, reverse=True):
		pattern = r"(?<![\w-])" + re.escape(value) + r"(?![\w-])"
		if re.search(pattern, text):
			found.add(value)
			text = re.sub(pattern, " ", text)
	return found


# ---------------------------------------------------------------- frozen card (signed packs)

FROZEN_FIELD_KEYS = (
	"fieldname", "label", "fieldtype", "table", "origin", "mandatory", "reqd", "mandatory_depends_on", "depends_on",
	"default", "fetch_from", "read_only", "hidden", "via", "restricted",
)
DROP_SOURCE = ("line", "modified")
LINE_IN_KEY = re.compile(r":\d+(?=:|$)")


def frozen_card(card: dict) -> dict:
	"""The low-noise card for a signed pack: non-Standard items and mandatory fields; no timestamps, record dates or code
	line numbers, so a re-save or a code move leaves the hash alone (R59)."""
	out = {
		"doctype": card["doctype"],
		"fields": _sorted([_frozen_field(f) for f in card["fields"] if _keep_field(f)]),
		"naming": _frozen_naming(card["naming"]),
		"doctype_changes": _sorted([_strip(c) for c in card["doctype_changes"] if c["origin"] != STANDARD]),
		"workflow": (card["who"]["workflow"] or {}).get("name"),
		"custom_perms": card["who"]["perms"]["custom"],
	}
	for section in ("rules", "buttons", "dynamic", "created", "notifications", "assignments", "webhooks", "user_permissions", "dimensions", "hooks"):
		out[section] = _sorted([_strip(i) for i in card[section] if i.get("origin") != STANDARD])
	out["print_formats"] = _sorted([_strip(p) for p in card["print_formats"] if p.get("origin") != STANDARD or p.get("default")])
	if card.get("auto_repeat"):
		out["auto_repeat"] = {"origin": card["auto_repeat"]["origin"]}
	return out


def _keep_field(f: dict) -> bool:
	return f["origin"] != STANDARD or f.get("mandatory") or any(c["origin"] != STANDARD for c in f.get("changes", []))


def _frozen_field(f: dict) -> dict:
	out = {k: f[k] for k in FROZEN_FIELD_KEYS if k in f}
	out["source"] = _strip_source(f.get("source"))
	changes = [_strip(c) for c in f.get("changes", []) if c["origin"] != STANDARD]
	if changes:
		out["changes"] = _sorted(changes)
	return out


def _frozen_naming(naming: dict) -> dict:
	return {
		"autoname": naming.get("autoname"),
		"series": naming.get("series", []),
		"rules": _sorted([_strip(r) for r in naming.get("rules", [])]),
	}


def _strip(item: dict) -> dict:
	out = {k: v for k, v in item.items() if k not in ("source", "scope")}
	if "key" in out:
		out["key"] = LINE_IN_KEY.sub("", out["key"])
	if item.get("source"):
		out["source"] = _strip_source(item["source"])
	return out


def _strip_source(source: dict | None) -> dict | None:
	return {k: v for k, v in source.items() if k not in DROP_SOURCE} if source else None


def _sorted(rows: list) -> list:
	from flowlane.intel.signoff.snapshot import canonical

	return sorted(rows, key=canonical)
