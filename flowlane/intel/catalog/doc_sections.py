"""Document sections 5 (business rules & settings), 9 (reports, prints, notifications), 10 (integrations) and 11 (data
migration) — Plan 13. Registered in `register.sections.BUILDERS`; `register.document` imports this module.

Client views read the signed snapshot (pinned) or the design as a B / A would sign it (live) and show business fields
only; the builder view adds what is AUTO and never signed (current site values, origins, migration templates)."""

import json

import frappe

from flowlane.intel.register.sections import builder

SIGNED_BEFORE = "This version was signed before {0} were part of the pack."


def _curated(ctx) -> dict:
	from flowlane.intel.catalog.onebook import design_info

	return design_info(ctx.map)


@builder("settings")
def _settings(ctx) -> dict:
	"""§5: the rules and gates of stage A, and the settings inventory with the client's choices (schema 5)."""
	from flowlane.intel.catalog import settings

	snap = ctx.a_snap or {}
	names = {s["step_id"]: s["name"] for s in snap.get("steps", [])}
	out = {
		"rules": [
			{"step": names.get(r["step_id"]) or "Whole process", "type": r.get("rule_type"), "text": r.get("plain_text")}
			for r in sorted(snap.get("rules", []), key=lambda r: (names.get(r["step_id"]) or "", r.get("plain_text") or ""))
		],
		"gates": [{"gate": g["gate"], "from": NEW_DOC.get(g["from"], g["from"]), "to": g["to"], "open": g["open"], "effect": g.get("effect")} for g in snap.get("gates", [])],
		"settings": [],
	}
	info = _curated(ctx)
	if ctx.live:  # what stage A would sign now, including choices on settings the catalog since retired (M5)
		if not info["curated"]:
			out["note"] = info["note"]
			return out
		signed = settings.snapshot_rows(ctx.map)
		out["conflicts"] = [{"label": c["label"], "rows": [{k: r[k] for k in ("cycle", "chosen_value", "reason")} for r in c["rows"]]} for c in settings.conflicts(ctx.map)]
	elif "settings" in snap:  # pinned: the signed rows, whatever the catalog says today
		signed = snap["settings"]
	else:
		out["note"] = SIGNED_BEFORE.format("setting choices") if info["curated"] else info["note"]
		return out
	live = {r["setting_key"]: r for r in settings.inventory(ctx.map)} if ctx.view == "builder" and info["curated"] else {}
	labels = _labels([s["setting"] for s in signed])
	rows = []
	for s in sorted(signed, key=lambda s: (labels.get(s["setting"], {}).get("sequence") or 0, s["setting"])):
		meta = labels.get(s["setting"], {})
		fieldtype = meta.get("fieldtype")
		row = {
			"setting": s["setting"],
			"label": meta.get("label") or s["setting"],
			"flow_effect": meta.get("flow_effect"),
			"chosen_value": _shown(fieldtype, s.get("chosen_value")),
			"recommended_value": _shown(fieldtype, s.get("recommended_value")),
			"reason": s.get("reason"),
			"deviates": settings.normalise(fieldtype, s.get("chosen_value")) != settings.normalise(fieldtype, s.get("recommended_value")),
		}
		if ctx.view == "builder" and s["setting"] in live:  # AUTO, never signed: the value the site has now
			now = live[s["setting"]]
			row.update(current_value=_shown(fieldtype, now["current_value"]), origin=now["origin"], value_origin=now["value_origin"], client_confirmed=now["client_confirmed"])
		rows.append(row)
	out["settings"] = rows
	out["undecided"] = sum(1 for r in live.values() if not r["choice"]) if ctx.live else 0
	return out


NEW_DOC = {"__new__": "Created directly"}  # a gate whose path starts without a source document


def _shown(fieldtype: str | None, value):
	"""Business wording for a value (R95): a tick box reads Yes / No, never 1 / 0."""
	from flowlane.intel.catalog import settings

	if fieldtype in settings.CHECK_TYPES and value not in (None, ""):
		return "Yes" if settings.normalise(fieldtype, value) == "1" else "No"
	return value


def _labels(keys: list[str]) -> dict:
	rows = frappe.get_all("Intel Setting Item", filters={"setting_key": ["in", keys or [""]]}, fields=["setting_key", "label", "flow_effect", "fieldtype", "sequence"])
	return {r.setting_key: r for r in rows}


def _b_rows(ctx, key: str, live_reader) -> tuple[list | None, str | None]:
	"""The rows a section shows: live — what a B would sign now; pinned — the B snapshot (or why there is none)."""
	if ctx.live:
		return live_reader(ctx.map), None
	if not ctx.b_snap:
		return None, "Stage B is not signed yet for this version."
	if key not in ctx.b_snap:
		return None, SIGNED_BEFORE.format({"outputs": "reports, prints and notifications", "integrations": "integrations", "migration": "data migration entities"}[key])
	return ctx.b_snap[key], None


@builder("outputs")
def _outputs(ctx) -> dict:
	"""§9: reports, prints, notifications and dashboards — standard ones used, new ones and changes (with the
	requirement they answer). The builder view adds the AUTO inventory rows nobody decided yet and their origin."""
	from flowlane.intel.register import inventories

	rows, note = _b_rows(ctx, "outputs", inventories.snapshot_outputs)
	if rows is None:
		return {"groups": [], "note": note}
	saved = {(r.output_type, r.ref_name): r for r in frappe.get_all(inventories.OUTPUT, filters={"process_map": ctx.map}, fields=["output_type", "ref_name", "standard", "origin"])}
	out_rows = []
	for r in rows:
		auto = saved.get((r["output_type"], r["ref_name"]))
		origin = "New" if r.get("use") == "New" else (auto.origin if auto else None)  # new to the client's standard (M6)
		out_rows.append({**r, "standard": bool(auto and auto.standard), "origin": origin})
	out = {"counts": _use_counts(out_rows)}
	if ctx.view == "builder":
		out["groups"] = _grouped(out_rows, inventories.OUTPUT_TYPES)
	else:  # the client reads the decisions; standard outputs kept as delivered are a count per type (M6)
		kept = [r for r in out_rows if r.get("use") == "Use" and r["standard"]]
		out["kept_standard"] = {t: n for t in inventories.OUTPUT_TYPES if (n := sum(1 for r in kept if r["output_type"] == t))}
		out["groups"] = _grouped([r for r in out_rows if not (r.get("use") == "Use" and r["standard"])], inventories.OUTPUT_TYPES)
	if ctx.view == "builder":
		undecided = [r for r in inventories.output_inventory(ctx.map) if not r["item"]]
		out["undecided"] = [{k: r.get(k) for k in ("output_type", "ref_name", "ref_doctype", "step_code", "origin", "standard")} for r in undecided]
	return out


def _grouped(rows: list[dict], order: tuple) -> list[dict]:
	groups = []
	for t in order:
		items = sorted([r for r in rows if r["output_type"] == t], key=lambda r: (r.get("step_code") or "~", r["ref_name"]))
		if items:
			groups.append({"output_type": t, "items": items})
	return groups


def _use_counts(rows: list[dict]) -> dict:
	out = {}
	for r in rows:
		out[r.get("use") or "Undecided"] = out.get(r.get("use") or "Undecided", 0) + 1
	return out


@builder("integrations")
def _integrations(ctx) -> dict:
	"""§10: the integrations register (direction, system, trigger, payload, frequency, errors, owner)."""
	from flowlane.intel.register import inventories

	rows, note = _b_rows(ctx, "integrations", inventories.snapshot_integrations)
	if rows is None:
		return {"rows": [], "note": note}
	rows = sorted(rows, key=lambda r: r["int_id"])
	if ctx.view == "builder":
		extra = {r.int_id: r for r in frappe.get_all(inventories.INTEGRATION, filters={"process_map": ctx.map}, fields=["int_id", "owner_user", "source_ref", "source_host", "requirement"])}
		rows = [{**r, "owner_user": extra.get(r["int_id"], {}).get("owner_user"), "source_ref": extra.get(r["int_id"], {}).get("source_ref"), "source_host": extra.get(r["int_id"], {}).get("source_host"), "warnings": inventories.integration_warnings(extra.get(r["int_id"]) or {})} for r in rows]
	return {"rows": rows}


@builder("migration")
def _migration(ctx) -> dict:
	"""§11: per entity the source, volume, cleansing owner, cut-off, checks and method; the builder view adds the AUTO
	column template (mandatory columns, links, child tables)."""
	from flowlane.intel.register import inventories

	rows, note = _b_rows(ctx, "migration", inventories.snapshot_migration)
	if rows is None:
		return {"rows": [], "note": note}
	meta = {r.entity: r for r in frappe.get_all(inventories.ENTITY, filters={"process_map": ctx.map}, fields=["entity", "label", "sequence", "template_json"])}
	out_rows = []
	for r in sorted(rows, key=lambda r: ((meta.get(r["entity"]) or {}).get("sequence") or 99, r["entity"])):
		row = {**r, "label": (meta.get(r["entity"]) or {}).get("label") or r["entity"]}
		if ctx.view == "builder" and meta.get(r["entity"]) and meta[r["entity"]].template_json:
			t = json.loads(meta[r["entity"]].template_json)
			row["template"] = {
				"columns": len(t["columns"]),
				"mandatory": [c["label"] for c in t["columns"] if c["reqd"]],
				"child_tables": {k: len(v["columns"]) for k, v in t["child_tables"].items()},
			}
		out_rows.append(row)
	out = {"rows": out_rows}
	if not out_rows and not _curated(ctx)["curated"]:
		out["note"] = "Catalog not curated for this cycle: no catalog entities to draft"
	return out
