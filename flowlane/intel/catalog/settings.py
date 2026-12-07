# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Settings inventory (standard §3 section 5, Plan 13 Task 2): the settings that change a cycle's flow, the catalog's
recommended value with its reason, and the client's choice per design.

- Catalog rows (`Intel Setting Item`, key `<cycle>:<Settings DocType>.<field>`) come from
  `seed/onebook/settings_<cycle>.json`. Each is checked against the site meta at seed time; a field the site does not
  have, or a recommendation that is not a valid value of the field, is skipped with a note (never an error).
- A design's choice (`Intel Setting Choice`) freezes the recommendation it was decided against; a choice that differs
  needs a reason. The current site value is AUTO: read every time, never stored as a choice and never hashed (so a site
  change does not move a signed pack).
- Stage A (schema 5) signs `settings: [{setting, chosen_value, recommended_value, reason}]` on the Overall lane.
"""

import json

import frappe

from flowlane.intel.graph.site_config import _current_value

ITEM = "Intel Setting Item"
CHOICE = "Intel Setting Choice"
CHECK_TYPES = ("Check",)
NUMBER_TYPES = ("Int", "Float", "Currency", "Percent")
SNAPSHOT_KEYS = ("setting", "chosen_value", "recommended_value", "reason")


def setting_key(cycle: str, settings_doctype: str, fieldname: str) -> str:
	return f"{cycle}:{settings_doctype}.{fieldname}"


# ---------------------------------------------------------------- values (pure)


def normalise(fieldtype: str | None, value) -> str:
	"""A value as the inventory compares and stores it: Check "0" / "1", numbers without trailing zeros, text as is."""
	if value is None:
		return ""
	if fieldtype in CHECK_TYPES:
		return "1" if str(value).strip().lower() in ("1", "true", "yes", "1.0") else "0"
	if fieldtype in NUMBER_TYPES:
		try:
			number = float(value)
		except (TypeError, ValueError):
			return str(value).strip()
		return str(int(number)) if number == int(number) else repr(number)
	return str(value).strip()


def options_of(item: dict) -> list[str]:
	return [o for o in (item.get("options") or "").split("\n") if o.strip()]


def value_problem(item: dict, value) -> str | None:
	"""Why `value` cannot be a value of the item's field (None when it can). Link targets are checked by the caller."""
	fieldtype, text = item.get("fieldtype"), "" if value is None else str(value).strip()
	if fieldtype == "Select" and text not in options_of(item):
		return f"{text or '(empty)'} is not one of {', '.join(options_of(item))}"
	if fieldtype in CHECK_TYPES and text not in ("0", "1"):
		return f"{text or '(empty)'} is not 0 or 1"
	if fieldtype in NUMBER_TYPES:
		try:
			float(text)
		except ValueError:
			return f"{text or '(empty)'} is not a number"
	return None


def check_choice(item: dict, chosen, reason: str | None) -> None:
	"""Raise when the chosen value is not a value of the field, or differs from the recommendation without a reason."""
	fieldtype = item.get("fieldtype")
	value = normalise(fieldtype, chosen)
	if chosen in (None, "") and fieldtype not in ("Link", "Data"):
		frappe.throw(frappe._("Choose a value for {0}").format(item.get("label") or item.get("setting_key")))
	problem = value_problem(item, value)
	if problem:
		frappe.throw(frappe._("{0}: {1}").format(item.get("label") or item.get("setting_key"), problem))
	if value != normalise(fieldtype, item.get("recommended_value")) and not (reason or "").strip():
		frappe.throw(
			frappe._("{0}: the choice differs from the recommended value {1}; give the reason").format(
				item.get("label") or item.get("setting_key"), item.get("recommended_value") or "(empty)"
			)
		)


# ---------------------------------------------------------------- catalog seed


def load_seed(seed: dict) -> dict:
	"""The catalog loader (onebook.ensure_onebook_catalog): settings_<cycle>.json of every curated cycle."""
	from flowlane.intel.catalog.onebook import rows_of

	rows = [{**r, "cycle": c} for c in seed["cycles"] for r in rows_of(f"settings_{c.lower()}.json")]
	return load_items(rows, seed["version"])


def load_items(rows: list[dict], version: str) -> dict:
	"""Upsert catalog rows by key after checking each against the site meta; rows of a cycle that the seed no longer
	lists are retired (never deleted, keys never reused). Returns {count, skipped}."""
	out = {"count": 0, "skipped": []}
	seen_cycles, seen = set(), set()
	for seq, row in enumerate(rows, 1):
		dt, field, cycle = row["settings_doctype"], row["fieldname"], row["cycle"]
		key = setting_key(cycle, dt, field)
		seen_cycles.add(cycle)
		df = _field(dt, field)
		if not df:
			out["skipped"].append(f"Setting {dt}.{field} is not on this site: skipped")
			continue
		item = {"setting_key": key, "fieldtype": df.fieldtype, "options": df.options if df.fieldtype in ("Select", "Link") else None, "label": row.get("label") or df.label}
		recommended = normalise(df.fieldtype, row.get("recommended_value"))
		problem = value_problem(item, recommended) or _link_problem(item, recommended)
		if problem:
			out["skipped"].append(f"Setting {key}: recommended value {problem}: skipped")
			continue
		values = {
			**item,
			"cycle": cycle,
			"settings_doctype": dt,
			"fieldname": field,
			"flow_effect": row.get("flow_effect"),
			"step_codes": json.dumps(row.get("step_codes") or []),
			"gate": _gate(row.get("gate")),
			"recommended_value": recommended,
			"recommendation_reason": row.get("recommendation_reason"),
			"catalog_version": version,
			"retired": 0,
			"sequence": row.get("sequence") or seq,
		}
		_upsert(key, values)
		seen.add(key)
		out["count"] += 1
	for name in frappe.get_all(ITEM, filters={"cycle": ["in", list(seen_cycles) or [""]], "retired": 0}, pluck="name"):
		if name not in seen:
			frappe.db.set_value(ITEM, name, "retired", 1, update_modified=False)
	return out


def _field(dt: str, field: str):
	if not frappe.db.exists("DocType", dt):
		return None
	return frappe.get_meta(dt).get_field(field)


def _link_problem(item: dict, value: str) -> str | None:
	if item.get("fieldtype") == "Link" and value and not frappe.db.exists(item.get("options"), value):
		return f"{value} is not a {item.get('options')} on this site"
	return None


def _gate(natural_key: str | None) -> str | None:
	"""Intel Setting Gate rows are keyed by `<Settings DocType>.<field>` (snapshot._gates); the first matching row."""
	if not natural_key:
		return None
	dt, _, field = natural_key.rpartition(".")
	return frappe.db.get_value("Intel Setting Gate", {"settings_doctype": dt, "fieldname": field}, "name", order_by="name asc")


def _upsert(key: str, values: dict) -> None:
	if frappe.db.exists(ITEM, key):
		doc = frappe.get_doc(ITEM, key)
		before = {k: doc.get(k) for k in values}
		doc.update(values)
		if before != {k: doc.get(k) for k in values}:
			doc.flags.ignore_links = True
			doc.save(ignore_permissions=True)
		return
	doc = frappe.get_doc({"doctype": ITEM, **values})
	doc.flags.ignore_links = True
	doc.insert(ignore_permissions=True)


# ---------------------------------------------------------------- per design


def _items(cycle: str) -> list:
	return frappe.get_all(
		ITEM,
		filters={"cycle": cycle, "retired": 0},
		fields=["name", "setting_key", "settings_doctype", "fieldname", "label", "fieldtype", "options", "flow_effect", "step_codes", "gate", "recommended_value", "recommendation_reason", "sequence"],
		order_by="sequence asc, setting_key asc",
	)


def inventory(map: str) -> list[dict]:
	"""One row per catalog setting of the design's cycle: AUTO current value (read now) and origin, the catalog's
	recommendation, and the client's choice with its reason."""
	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	choices = {c.setting_item: c for c in frappe.get_all(CHOICE, filters={"process_map": map}, fields=["name", "setting_item", "chosen_value", "recommended_value", "reason", "decided_by", "client_confirmed"])}
	out = []
	for item in _items(cycle):
		choice = choices.get(item.name)
		current = normalise(item.fieldtype, _current_value(item.settings_doctype, item.fieldname))
		recommended = choice.recommended_value if choice else item.recommended_value
		chosen = choice.chosen_value if choice else None
		out.append(
			{
				"setting_key": item.setting_key,
				"settings_doctype": item.settings_doctype,
				"fieldname": item.fieldname,
				"label": item.label,
				"fieldtype": item.fieldtype,
				"options": options_of(item) if item.fieldtype == "Select" else (["0", "1"] if item.fieldtype in CHECK_TYPES else []),
				"link_doctype": item.options if item.fieldtype == "Link" else None,
				"flow_effect": item.flow_effect,
				"step_codes": json.loads(item.step_codes or "[]"),
				"current_value": current,
				"recommended_value": recommended,
				"recommendation_reason": item.recommendation_reason,
				"catalog_recommended": item.recommended_value,
				"choice": choice.name if choice else None,
				"chosen_value": chosen,
				"reason": choice.reason if choice else None,
				"decided_by": choice.decided_by if choice else None,
				"client_confirmed": bool(choice.client_confirmed) if choice else False,
				"deviates": bool(choice) and normalise(item.fieldtype, chosen) != normalise(item.fieldtype, recommended),
				"site_differs": bool(choice) and current != normalise(item.fieldtype, chosen),
				"gate_effect": gate_effect(item.settings_doctype, item.fieldname, chosen if choice else recommended),
				**_origin(item.settings_doctype, item.fieldname, item.fieldtype, current),
			}
		)
	return out


def gate_effect(settings_doctype: str, fieldname: str, value) -> list[dict]:
	"""The paths of the flow this setting opens or closes at `value` (Intel Setting Gate rows, by natural key)."""
	gates = frappe.get_all(
		"Intel Setting Gate", filters={"settings_doctype": settings_doctype, "fieldname": fieldname}, fields=["value", "effect", "plain_label", "from_doctype", "to_doctype"], order_by="name asc"
	)
	out = []
	for g in gates:
		matches = str(value if value is not None else "") == str(g.value)
		out.append({"path": g.plain_label, "open": matches if g.effect == "Opens" else not matches})
	return out


def _origin(settings_doctype: str, fieldname: str, fieldtype: str, current: str) -> dict:
	"""Step-card classification (R56, R56a) of the setting: the field's own origin (Standard, or Configured / Custom when
	a Custom Field), and whether the site's value is the shipped default (Standard) or was set on the settings screen
	(Configured via <screen>)."""
	from flowlane.intel.stepcard import fields as card_fields

	try:
		item = next((i for i in card_fields.field_items(settings_doctype) if i.get("fieldname") == fieldname and not i.get("table")), {})
		std = card_fields.standard_json(settings_doctype) or {"fields": {}}
	except Exception:
		return {"origin": None, "value_origin": None}
	df = std["fields"].get(fieldname) or {}
	default = df.get("default")
	if fieldtype == "Select" and default in (None, ""):  # a Select without a default starts at its first option
		default = next((o for o in (df.get("options") or "").split("\n") if o.strip()), None)
	default = normalise(fieldtype, default)
	return {
		"origin": item.get("origin"),
		"value_origin": "Standard" if current == default else f"Configured via {settings_doctype}",
	}


def draft_choices(map: str) -> int:
	"""A choice equal to the recommendation for every setting the design has not decided yet (idempotent)."""
	from flowlane.intel.design.guard import intel_write

	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	have = set(frappe.get_all(CHOICE, filters={"process_map": map}, pluck="setting_item"))
	made = 0
	with intel_write():
		for item in _items(cycle):
			if item.name in have:
				continue
			doc = frappe.get_doc({"doctype": CHOICE, "process_map": map, "setting_item": item.name, "chosen_value": item.recommended_value})
			doc.flags.draft = True  # a draft is the catalog's value, not anyone's decision yet
			doc.insert(ignore_permissions=True)
			made += 1
	return made


CHOICE_IMMUTABLE = ("process_map", "setting_item", "recommended_value")


def validate_choice(doc) -> None:
	item = frappe.db.get_value(ITEM, doc.setting_item, ["name", "setting_key", "cycle", "label", "fieldtype", "options", "recommended_value", "retired", "settings_doctype", "fieldname"], as_dict=True)
	if not item:
		frappe.throw(frappe._("Unknown setting {0}").format(doc.setting_item))
	before = doc.get_doc_before_save()
	if before:
		for f in CHOICE_IMMUTABLE:
			if before.get(f) != doc.get(f):
				frappe.throw(frappe._("{0} of a setting choice never changes").format(doc.meta.get_label(f)))
	else:
		if item.retired:
			frappe.throw(frappe._("Setting {0} is retired from the catalog").format(item.setting_key))
		doc.recommended_value = item.recommended_value  # frozen: the recommendation the client decided against
		if frappe.db.exists(CHOICE, {"process_map": doc.process_map, "setting_item": doc.setting_item, "name": ["!=", doc.name]}):
			frappe.throw(frappe._("This design already has a choice for {0}").format(item.label))
	if frappe.db.get_value("Flowlane Process Map", doc.process_map, "intel_cycle") != item.cycle:
		frappe.throw(frappe._("Setting {0} belongs to another cycle").format(item.setting_key))
	doc.settings_doctype, doc.fieldname = item.settings_doctype, item.fieldname
	doc.chosen_value = normalise(item.fieldtype, doc.chosen_value)
	doc.reason = " ".join((doc.reason or "").split())[:500] or None
	check_choice({**item, "recommended_value": doc.recommended_value}, doc.chosen_value, doc.reason)
	problem = _link_problem(item, doc.chosen_value)
	if problem:
		frappe.throw(frappe._("{0}: {1}").format(item.label, problem))
	if not doc.flags.get("draft") and not doc.decided_by and (not before or before.chosen_value != doc.chosen_value):
		doc.decided_by = frappe.session.user


def snapshot_rows(map: str) -> list[dict]:
	"""What stage A signs (schema 5): each choice by its catalog key — no current value, no user (R90 of the plan)."""
	rows = frappe.get_all(CHOICE, filters={"process_map": map}, fields=["setting_item", "chosen_value", "recommended_value", "reason"])
	keys = dict(frappe.get_all(ITEM, filters={"name": ["in", [r.setting_item for r in rows] or [""]]}, fields=["name", "setting_key"], as_list=True))
	return [{"setting": keys.get(r.setting_item, r.setting_item), "chosen_value": r.chosen_value, "recommended_value": r.recommended_value, "reason": r.reason} for r in rows]
