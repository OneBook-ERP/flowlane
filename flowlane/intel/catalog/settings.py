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


CHOICE_FIELDS = ["name", "process_map", "company", "setting_item", "settings_doctype", "fieldname", "chosen_value", "recommended_value", "reason", "decided_by", "client_confirmed", "creation"]


def _design(map: str):
	return frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_company"], as_dict=True) or frappe._dict()


def _field_key(row) -> tuple:
	return (row.settings_doctype, row.fieldname)


def company_choices(company: str) -> dict:
	"""Every choice of a company grouped by `(Settings DocType, field)`: a Single settings field has one value for the
	whole site, so the company decides it once and every cycle that lists it shows that choice (I1). Rows made before
	this rule (one per design) can still be several per field."""
	out = {}
	for c in frappe.get_all(CHOICE, filters={"company": company}, fields=CHOICE_FIELDS, order_by="creation asc"):
		out.setdefault(_field_key(c), []).append(c)
	return out


def choice_for(map: str, rows: list | None):
	"""The choice a design shows and signs for one field: its own legacy row first, else the company's shared one."""
	if not rows:
		return None
	return next((r for r in rows if r.process_map == map), rows[0])


def _same(a, b, fieldtype=None) -> bool:
	return normalise(fieldtype, a.chosen_value) == normalise(fieldtype, b.chosen_value) and (a.reason or "") == (b.reason or "")


def conflict_of(rows: list | None, fieldtype=None) -> list[dict]:
	"""Rows of one company field that disagree (value or reason): what each design chose; empty when they agree."""
	if not rows or len(rows) < 2:
		return []
	maps = {m.name: m for m in frappe.get_all("Flowlane Process Map", filters={"name": ["in", [r.process_map for r in rows]]}, fields=["name", "intel_cycle", "intel_archived"])}
	rows = [r for r in rows if not (maps.get(r.process_map) or {}).get("intel_archived")]  # an archived design signs nothing new (N-m1)
	if len(rows) < 2 or all(_same(rows[0], r, fieldtype) for r in rows[1:]):
		return []
	return [{"choice": r.name, "cycle": maps[r.process_map].intel_cycle if r.process_map in maps else None, "process_map": r.process_map, "chosen_value": r.chosen_value, "reason": r.reason, "signed_a": _signed_a(r.process_map)} for r in rows]


def _signed_a(map: str) -> str | None:
	"""The version of the design's latest signed stage A (a resolve can make it stale), if any."""
	from flowlane.intel.signoff import stages

	pack = stages.latest_signed_a(map)
	return frappe.db.get_value("Intel Signed Pack", pack.name, "version") if pack else None


def conflicts(map: str) -> list[dict]:
	"""Fields of the design's cycle whose company choices disagree (I1): stage A cannot be signed while any is open."""
	m = _design(map)
	if not m.intel_cycle:
		return []
	grouped = company_choices(m.intel_company)
	out = []
	for item in _items(m.intel_cycle):
		rows = grouped.get(_field_key(item))
		found = conflict_of(rows, item.fieldtype)
		if found:
			out.append({"setting_key": item.setting_key, "label": item.label, "settings_doctype": item.settings_doctype, "fieldname": item.fieldname, "rows": found})
	return out


def conflict_blockers(map: str) -> list[str]:
	return [
		frappe._("{0}: the company's designs chose different values ({1}); keep one choice before signing").format(
			c["label"], "; ".join(f"{r['cycle']} {r['chosen_value']}" for r in c["rows"])
		)
		for c in conflicts(map)
	]


def resolve_conflict(company: str, settings_doctype: str, fieldname: str, keep: str) -> int:
	"""Keep one choice for a company field and delete the others (their designs then show the kept one)."""
	from flowlane.intel.design.guard import intel_write

	rows = company_choices(company).get((settings_doctype, fieldname)) or []
	if keep not in [r.name for r in rows]:
		frappe.throw(frappe._("{0} is not a choice of {1} for {2}.{3}").format(keep, company, settings_doctype, fieldname))
	removed = 0
	with intel_write():
		for r in rows:
			if r.name != keep:
				frappe.delete_doc(CHOICE, r.name, ignore_permissions=True, force=True)
				removed += 1
	return removed


def merge_identical(company: str | None = None) -> int:
	"""Fold legacy per-design rows of a company field that agree in value, reason and frozen recommendation into one
	(the oldest; client confirmation kept): nothing any design signs changes. Rows that disagree stay (a conflict)."""
	from flowlane.intel.design.guard import intel_write

	companies = [company] if company else frappe.get_all(CHOICE, distinct=True, pluck="company", filters={"company": ["is", "set"]})
	removed = 0
	with intel_write():
		for co in companies:
			for rows in company_choices(co).values():
				keep, rest = rows[0], rows[1:]
				same = [r for r in rest if _same(keep, r) and (r.recommended_value or "") == (keep.recommended_value or "")]
				if len(same) != len(rest):
					continue
				if any(r.client_confirmed for r in same) and not keep.client_confirmed:
					frappe.db.set_value(CHOICE, keep.name, "client_confirmed", 1, update_modified=False)
				for r in same:
					frappe.delete_doc(CHOICE, r.name, ignore_permissions=True, force=True)
					removed += 1
	return removed


def inventory(map: str) -> list[dict]:
	"""One row per catalog setting of the design's cycle: AUTO current value (read now) and origin, the catalog's
	recommendation, and the company's choice (shared by every cycle that lists the field) with its reason."""
	m = _design(map)
	grouped = company_choices(m.intel_company)
	cycles = _cycles_listing(m.intel_company)
	out = []
	for item in _items(m.intel_cycle):
		rows = grouped.get(_field_key(item))
		choice = choice_for(map, rows)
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
				"shared_with": sorted(c for c in cycles.get(_field_key(item), ()) if c != m.intel_cycle),
				"conflict": conflict_of(rows, item.fieldtype),
				**_origin(item.settings_doctype, item.fieldname, item.fieldtype, current),
			}
		)
	return out


def _cycles_listing(company: str) -> dict:
	"""(Settings DocType, field) -> the cycles of the company's designs whose catalog lists it."""
	cycles = set(frappe.get_all("Flowlane Process Map", filters={"intel_company": company, "intel_role": ["is", "set"], "intel_archived": 0}, pluck="intel_cycle"))
	out = {}
	for i in frappe.get_all(ITEM, filters={"cycle": ["in", list(cycles) or [""]], "retired": 0}, fields=["cycle", "settings_doctype", "fieldname"]):
		out.setdefault((i.settings_doctype, i.fieldname), set()).add(i.cycle)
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
	"""A choice equal to the recommendation for every setting the company has not decided yet (idempotent; a field
	another cycle's design already decided is shared, not drafted again)."""
	from flowlane.intel.design.guard import intel_write

	m = _design(map)
	have = set(company_choices(m.intel_company))
	made = 0
	with intel_write():
		for item in _items(m.intel_cycle):
			if _field_key(item) in have:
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
		kept = doc.flags.get("keep_recommendation")  # a clone keeps the recommendation its source decided against (M15)
		doc.recommended_value = item.recommended_value if kept is None else kept  # frozen
	m = _design(doc.process_map)
	if m.intel_cycle != item.cycle:
		frappe.throw(frappe._("Setting {0} belongs to another cycle").format(item.setting_key))
	doc.company = m.intel_company
	doc.settings_doctype, doc.fieldname = item.settings_doctype, item.fieldname
	if not before:  # one choice per company and field: every cycle listing it shares it (I1)
		other = frappe.db.get_value(CHOICE, {"company": doc.company, "settings_doctype": doc.settings_doctype, "fieldname": doc.fieldname, "name": ["!=", doc.name or ""]}, "process_map", for_update=True)  # locks the index range: two inserts cannot both pass (R165)
		if other:
			cycle = frappe.db.get_value("Flowlane Process Map", other, "intel_cycle")
			frappe.throw(frappe._("{0} already chose {1} (in its {2} design): edit that choice, it is shared by every cycle").format(doc.company, item.label, cycle))
	doc.chosen_value = normalise(item.fieldtype, doc.chosen_value)
	doc.reason = " ".join((doc.reason or "").split())[:500] or None
	check_choice({**item, "recommended_value": doc.recommended_value}, doc.chosen_value, doc.reason)
	problem = _link_problem(item, doc.chosen_value)
	if problem:
		frappe.throw(frappe._("{0}: {1}").format(item.label, problem))
	if doc.flags.get("draft"):
		doc.decided_by = None  # the catalog's value, nobody's decision yet
	elif not before or before.chosen_value != doc.chosen_value:
		doc.decided_by = frappe.session.user  # server-only: whoever records a new value decided it
	else:
		doc.decided_by = before.decided_by


def snapshot_rows(map: str) -> list[dict]:
	"""What stage A signs (schema 5): each choice by the design's catalog key — no current value, no user (R131). The
	design's own (legacy) rows, then the company's shared choices for the other fields its cycle lists (I1)."""
	m = _design(map)
	items = frappe.get_all(ITEM, filters={"cycle": m.intel_cycle}, fields=["name", "setting_key", "settings_doctype", "fieldname", "retired"], order_by="retired asc, name asc")
	key_of = {}
	for i in items:
		key_of.setdefault((i.settings_doctype, i.fieldname), i.setting_key)
	names = {i.name: i.setting_key for i in items}
	out = []
	for field, rows in company_choices(m.intel_company).items():
		own = [r for r in rows if r.process_map == map]
		for r in own:
			out.append(_signed_row(names.get(r.setting_item, r.setting_item), r))
		if not own and field in key_of:
			out.append(_signed_row(key_of[field], rows[0]))
	return out


def snapshot_source(map: str) -> list[str]:
	"""Names of the choices a design shows: its own rows, then the company's shared ones for its cycle's fields."""
	m = _design(map)
	fields = {(i.settings_doctype, i.fieldname) for i in _items(m.intel_cycle)}
	out = []
	for field, rows in company_choices(m.intel_company).items():
		own = [r.name for r in rows if r.process_map == map]
		out += own or ([rows[0].name] if field in fields else [])
	return out


def _signed_row(key: str, r) -> dict:
	return {"setting": key, "chosen_value": r.chosen_value, "recommended_value": r.recommended_value, "reason": r.reason}
