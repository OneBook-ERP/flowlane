"""Document sections 5 (business rules & settings), 9 (reports, prints, notifications), 10 (integrations) and 11 (data
migration) — Plan 13. Registered in `register.sections.BUILDERS`; `register.document` imports this module.

Client views read the signed snapshot (pinned) or the design as a B / A would sign it (live) and show business fields
only; the builder view adds what is AUTO and never signed (current site values, origins, migration templates)."""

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
		"gates": [{"gate": g["gate"], "from": g["from"], "to": g["to"], "open": g["open"], "effect": g.get("effect")} for g in snap.get("gates", [])],
		"settings": [],
	}
	info = _curated(ctx)
	if not info["curated"]:
		out["note"] = info["note"]
		return out
	live = {r["setting_key"]: r for r in settings.inventory(ctx.map)}
	if ctx.live:
		signed = [{k: r[k] for k in ("chosen_value", "recommended_value", "reason")} | {"setting": key} for key, r in live.items() if r["choice"]]
	elif "settings" in snap:
		signed = snap["settings"]
	else:
		out["note"] = SIGNED_BEFORE.format("setting choices")
		return out
	labels = _labels([s["setting"] for s in signed])
	rows = []
	for s in sorted(signed, key=lambda s: (labels.get(s["setting"], {}).get("sequence") or 0, s["setting"])):
		meta = labels.get(s["setting"], {})
		fieldtype = meta.get("fieldtype")
		row = {
			"setting": s["setting"],
			"label": meta.get("label") or s["setting"],
			"flow_effect": meta.get("flow_effect"),
			"chosen_value": s.get("chosen_value"),
			"recommended_value": s.get("recommended_value"),
			"reason": s.get("reason"),
			"deviates": settings.normalise(fieldtype, s.get("chosen_value")) != settings.normalise(fieldtype, s.get("recommended_value")),
		}
		if ctx.view == "builder" and s["setting"] in live:  # AUTO, never signed: the value the site has now
			now = live[s["setting"]]
			row.update(current_value=now["current_value"], origin=now["origin"], value_origin=now["value_origin"], client_confirmed=now["client_confirmed"])
		rows.append(row)
	out["settings"] = rows
	out["undecided"] = sum(1 for r in live.values() if not r["choice"]) if ctx.live else 0
	return out


def _labels(keys: list[str]) -> dict:
	rows = frappe.get_all("Intel Setting Item", filters={"setting_key": ["in", keys or [""]]}, fields=["setting_key", "label", "flow_effect", "fieldtype", "sequence"])
	return {r.setting_key: r for r in rows}
