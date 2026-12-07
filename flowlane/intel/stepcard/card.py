"""Step card assembly (roadmap §4.8): one card per DocType, cached under a configuration stamp (R55), shown per node
(sub-type and status nodes get `focus` and item `scope`, R60) and frozen into signed packs (R59)."""

import copy
import hashlib
import hmac
import os
import re

import frappe

from flowlane.intel import nodes
from flowlane.intel.extract import hooks
from flowlane.intel.extract.code_edges import standard_apps
from flowlane.intel.graph import site_config
from flowlane.intel.stepcard import config, declared, fields, jsscan, origin, pyrules
from flowlane.intel.stepcard.origin import CONFIGURED, CUSTOM, STANDARD, compact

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
STAMP_GLOBAL = ("Server Script", "User Permission", "Accounting Dimension", "Intel Extractor Run", "Installed Application")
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


def get_card(doctype: str, fresh: bool = False) -> dict:
	"""The cached card, rebuilt when the stamp moves or a file the build read changed; `fresh` always rebuilds (a pack
	freezes what is on the site now, never a cached copy — R59a)."""
	key = f"intel_step_card|{doctype}|{stamp(doctype)}"
	entry = None if fresh else frappe.cache.get_value(key)
	if not entry or not origin.files_unchanged(entry["files"]):
		with origin.track_files() as files:
			card = build_card(doctype)
		entry = {"card": card, "files": files}
		frappe.cache.set_value(key, entry, expires_in_sec=CACHE_TTL)
	return entry["card"]


def stamp(doctype: str) -> str:
	"""Changes whenever a record the card reads is added, edited or deleted, the DocType's code files, an app's hooks or
	code root, the installed or standard apps, or the bench's Server Script switch change. Files the build read (base
	controllers, hook handlers, doctype_js) are checked on read (get_card)."""
	from frappe.utils.safe_exec import is_safe_exec_enabled

	doctypes = [doctype, *_child_doctypes(doctype)]
	parts = [str(frappe.db.get_value("DocType", doctype, "modified"))]
	for dt, field in STAMP_SOURCES:
		parts.append(_count_max(dt, {field: ["in", doctypes]}))
	parts += [_count_max(dt, {}) for dt in STAMP_GLOBAL]
	parts += [
		",".join(frappe.get_installed_apps()),
		",".join(standard_apps()),
		str(frappe.db.sql("select max(value) from tabSingles where doctype='Intel Settings' and field='modified'")[0][0]),
		str(is_safe_exec_enabled()),
		declared.signature(),
	]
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
		"hooks": _hooks(doctype, path, js["buttons"]),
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
		if dim and item["origin"] != CUSTOM and item.get("source", {}).get("doctype") == "Custom Field":
			item["origin"] = CONFIGURED
			item["via"] = f"Accounting Dimension {dim['name']}"
			item.pop("unattributed", None)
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


DOCTYPE_HOOKS = ("has_permission", "permission_query_conditions", "doctype_list_js", "doctype_tree_js", "extend_doctype_class")


def _hooks(doctype: str, json_path: str | None, buttons: list[dict]) -> list[dict]:
	"""Every hook of every installed app that touches the DocType, by the app that declares it: doc_events (also "*"),
	override / extend class, permission hooks, list and tree JS, and whitelisted-method overrides of the DocType's
	module or of a method its buttons call (those buttons say "overridden by <app>")."""
	out = []
	module = _controller_module(json_path)
	button_methods = {t.get("method") for b in buttons for t in b.get("targets", []) if t.get("method")}
	for app in frappe.get_installed_apps():
		get = lambda hook: frappe.get_hooks(hook, default={}, app_name=app) or {}  # noqa: E731
		for key, events in get("doc_events").items():
			keys = key if isinstance(key, list | tuple) else [key]
			if doctype not in keys and "*" not in keys or not isinstance(events, dict):
				continue
			for event, paths in events.items():
				for handler in _paths(paths):
					wildcard = doctype not in keys
					out.append(_hook(app, f"doc_events{'[*]' if wildcard else ''}:{event}", handler, wildcard))
		override = get("override_doctype_class").get(doctype)
		for handler in _paths(override)[-1:]:
			out.append(_hook(app, "override_doctype_class", handler))
		for hook in DOCTYPE_HOOKS:
			for handler in _paths(get(hook).get(doctype)):
				out.append(_hook(app, hook, handler))
		for original, replacement in get("override_whitelisted_methods").items():
			replacement = (_paths(replacement) or [None])[-1]
			if replacement and (original in button_methods or module and original.startswith(module + ".")):
				out.append(_hook(app, "override_whitelisted_methods", f"{original} → {replacement}"))
				_mark_overridden(buttons, original, replacement, app)
	return out


def _hook(app: str, event: str, handler: str, wildcard: bool = False) -> dict:
	return compact(
		{
			"key": f"hook:{event}:{handler}",
			"event": event,
			"handler": handler,
			"all_doctypes": wildcard,
			"origin": origin.app_tag(app),
			"source": {"note": f"hooks.py of {app}"},
		}
	)


def _paths(value) -> list[str]:
	values = value if isinstance(value, list | tuple) else [value]
	return [v for v in values if isinstance(v, str) and v]


def _controller_module(json_path: str | None) -> str | None:
	"""erpnext/erpnext/buying/doctype/purchase_order/purchase_order.json -> erpnext.buying.doctype.purchase_order.purchase_order"""
	rel = origin.relative(json_path) if json_path else None
	if not rel or rel == json_path:
		return None
	return ".".join(rel[: -len(".json")].split(os.sep)[1:])


def _mark_overridden(buttons: list[dict], original: str, replacement: str, app: str) -> None:
	for b in buttons:
		if not any(t.get("method") == original for t in b.get("targets", [])):
			continue
		b["overridden_by"] = {"app": app, "method": replacement}  # the button keeps its own origin; the hook is listed (N6)
		for link in b.get("transitions", []):
			link["overridden_by"] = app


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
			out.append(
				compact(
					{
						"key": item.get("key"),
						"kind": kind,
						"label": label + (" — disabled" if item.get("disabled") else ""),
						"origin": item["origin"],
						"via": item.get("via") if isinstance(item.get("via"), str) else None,
						"unattributed": item.get("unattributed"),
						"source": item.get("source"),
					}
				)
			)

	for f in card["fields"]:
		if not str(f.get("via") or "").startswith("Accounting Dimension"):  # listed once, as the dimension (M6)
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
		add("Server Script", s, f"{s['name']} ({s['event']})")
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


def node_card(cycle: str, node: str, fresh: bool = False) -> dict:
	doctype, value = nodes.split(node)
	if not frappe.db.exists("DocType", doctype):
		frappe.throw(frappe._("{0} is not a DocType on this site").format(doctype))
	card = copy.deepcopy(get_card(doctype, fresh=fresh))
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


# ---------------------------------------------------------------- redacted card (R63a)

# records whose conditions are site code or site configuration: their string literals (tokens, names, amounts as text)
# are masked for readers who are not consultants, and in every frozen card
REDACT_SOURCES = {"Server Script", "Client Script", "Notification", "Assignment Rule", "Webhook", "Workflow"}
SCRIPT_SOURCES = {"Server Script", "Client Script"}
REDACT_KEYS = ("condition", "unassign_condition", "close_condition", "plain", "subject", "value")
STRING_LITERAL = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'")
MASK = '"…"'


def redact(card: dict) -> dict:
	"""The card for a reader who is not a consultant: string literals masked in conditions of site records and of
	custom-app code, assignment users replaced by a count, webhook hosts hidden, workflow conditions masked. Every item
	that loses text keeps `condition_digest` (sha256 of the text before masking), so a frozen card still changes when
	a hidden threshold changes (R63a, R59c)."""
	out = copy.deepcopy(card)
	out["redacted"] = True
	for section in LIST_SECTIONS:
		for item in out.get(section) or []:
			if _masked_item(item):
				_digest(item)
				_mask(item)
	for item in out.get("assignments") or []:
		users = item.pop("users", None)
		if users:
			item["user_count"] = len(users)
	for item in out.get("webhooks") or []:
		_digest(item, ("target",))
		item["target"] = item.get("target", "").split(" ", 1)[0] + " (host hidden)"
	flow = (out.get("who") or {}).get("workflow")
	for t in (flow or {}).get("transitions") or []:
		_digest(t)
		_mask(t)
		if isinstance(t.get("parsed"), dict):
			t["parsed"] = {**t["parsed"], "value": MASK}
	if "customisations" in out:  # labels fall back to conditions: rebuild from the masked items (N4)
		out["customisations"] = customisations(out)
	return out


def _masked_item(item: dict) -> bool:
	if _record_doctype(item) in REDACT_SOURCES:
		return True
	source = item.get("source")
	return item.get("origin") == CUSTOM and isinstance(source, dict) and bool(source.get("file"))  # custom-app code (N7)


def _digest(item: dict, extra: tuple = ()) -> None:
	"""sha256 of the whitespace-normalised text that masking hides or freezing drops; kept once (first, unmasked)."""
	if "condition_digest" in item:
		return
	parts = [f"{k}={' '.join(item[k].split())}" for k in (*REDACT_KEYS, *extra) if isinstance(item.get(k), str) and item[k].strip()]
	if parts:
		item["condition_digest"] = keyed_digest("\n".join(parts))


def keyed_digest(text: str) -> str:
	"""HMAC-SHA256 under a key derived from the site's encryption key: stable on this site, so frozen hashes stay
	deterministic, but a short literal (a threshold, a status) cannot be found by hashing guesses (R59d)."""
	from frappe.utils.password import get_encryption_key

	key = hashlib.sha256(b"flowlane-step-card-digest|" + get_encryption_key().encode()).digest()
	return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()


def _record_doctype(item: dict) -> str | None:
	source = item.get("source")
	return source.get("doctype") if isinstance(source, dict) else None


def _mask(item: dict) -> None:
	for key in REDACT_KEYS:
		if isinstance(item.get(key), str):
			item[key] = STRING_LITERAL.sub(MASK, item[key])


# ---------------------------------------------------------------- frozen card (signed packs)

FROZEN_FIELD_KEYS = (
	"key", "fieldname", "label", "fieldtype", "table", "origin", "mandatory", "reqd", "mandatory_depends_on", "depends_on",
	"default", "fetch_from", "read_only", "hidden", "via", "unattributed", "restricted",
)
DROP_SOURCE = ("line", "modified")
LINE_IN_KEY = re.compile(r":\d+(?=:|$)")
PARSER_POSITION = re.compile(r"\s*\(\d+:\d+\)")  # acorn's "(line:column)" in a does-not-parse note (N5)
JS_UNREAD = "JavaScript not read"
MAX_REASON = 500
FROZEN_SECTIONS = (
	"rules", "buttons", "dynamic", "created", "notifications", "assignments", "webhooks", "user_permissions", "dimensions",
	"hooks", "handlers",
)
# design, not data: who holds a permission or an assignment changes with staff, not with the process (R59a)
FROZEN_DROP = ("users", "user_count", "active")


class StepCardError(frappe.ValidationError):
	pass


class JavaScriptUnread(StepCardError):
	"""The card's JavaScript could not be read; a consultant may acknowledge it with a reason (R59c)."""


def frozen_card(card: dict, js_unread_reason: str | None = None) -> dict:
	"""The low-noise card for a signed pack: non-Standard items, mandatory fields, the script lists and the notes; no
	timestamps, record dates, code line numbers, user counts or site-script code (conditions of Server and Client Script
	items are dropped, other site conditions masked, each with its `condition_digest`), so a re-save, a code move or a
	new user leaves the hash alone while a changed rule does not (R59, R59a, R59c). A card whose JavaScript could not be
	read is frozen only with a consultant's reason, which is frozen with it."""
	unread = [n for n in card.get("notes", []) if n.startswith(JS_UNREAD)]
	reason = " ".join((js_unread_reason or "").split())
	if len(reason) > MAX_REASON:
		raise StepCardError(frappe._("The reason may be at most {0} characters").format(MAX_REASON))
	if unread and not reason:
		raise JavaScriptUnread(
			frappe._(
				"JavaScript could not be read for {0} ({1}). Set flowlane_node_path in the site config, or submit again with a reason "
				"acknowledging that this step's buttons and script rules are not in the pack."
			).format(card["doctype"], unread[0])
		)
	card = redact(card) if not card.get("redacted") else card
	flow = card["who"]["workflow"] or {}
	out = {
		"doctype": card["doctype"],
		"fields": _sorted([_frozen_field(f) for f in card["fields"] if _keep_field(f)]),
		"naming": _frozen_naming(card["naming"]),
		"doctype_changes": _sorted([_strip(c) for c in card["doctype_changes"] if c["origin"] != STANDARD]),
		"workflow": flow.get("name"),
		"custom_perms": card["who"]["perms"]["custom"],
		"scripts": {kind: _sorted([_strip(s) for s in rows]) for kind, rows in card["scripts"].items()},
		"notes": sorted(PARSER_POSITION.sub("", LINE_IN_KEY.sub("", n)) for n in card.get("notes", [])),
	}
	digests = [t["condition_digest"] for t in flow.get("transitions") or [] if t.get("condition_digest")]
	if digests:
		out["workflow_digest"] = keyed_digest("\n".join(digests))
	if unread:
		out["js_unread_ack"] = reason
	for section in FROZEN_SECTIONS:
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
	out = {k: v for k, v in item.items() if k not in ("source", "scope", *FROZEN_DROP)}
	if _record_doctype(item) in SCRIPT_SOURCES:
		out.pop("condition", None)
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
