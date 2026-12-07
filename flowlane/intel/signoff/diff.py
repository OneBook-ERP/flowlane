"""Structural diff between two pack snapshots, plus the set of lanes whose content changed."""

from flowlane.intel.signoff.snapshot import canonical

SECTIONS = ("steps", "connections", "rules", "roles", "gaps", "scope", "context", "requirements", "gap_elements", "tests", "settings", "outputs", "integrations", "migration")
# identity of a row within its section; remaining fields are the "content" that can change
KEYS = {
	"steps": ("step_id",),
	"connections": ("from", "to", "kind", "transition", "variant"),
	"rules": ("step_id", "rule_type", "rule_field", "rule_op", "plain_text"),
	"roles": ("lane", "doctype_name", "action"),
	"gaps": ("step_id", "gap_type", "title"),
	"scope": ("kind", "text"),
	"context": ("kind", "text"),
	"requirements": ("req_id",),
	"gap_elements": ("gap_id",),
	"tests": ("test_id",),
	"settings": ("setting",),
	"outputs": ("output_type", "ref_name"),
	"integrations": ("int_id",),
	"migration": ("entity",),
}


def diff_snapshots(old: dict | None, new: dict) -> dict:
	added, removed, changed = {}, {}, {}
	for section in SECTIONS:
		old_rows = _index(section, (old or {}).get(section, []))
		new_rows = _index(section, new.get(section, []))
		added[section] = [new_rows[k] for k in sorted(new_rows.keys() - old_rows.keys())]
		removed[section] = [old_rows[k] for k in sorted(old_rows.keys() - new_rows.keys())]
		changed[section] = [
			{"key": k, "old": old_rows[k], "new": new_rows[k]}
			for k in sorted(old_rows.keys() & new_rows.keys())
			if old_rows[k] != new_rows[k]
		]
	out = {
		"added": added,
		"removed": removed,
		"changed": changed,
		"changed_lanes": _changed_lanes(old, new, added, removed, changed),
	}
	if "catalog" in new and (old or {}).get("catalog") != new["catalog"]:  # schema 5: the catalog the design is built on
		out["catalog"] = {"old": (old or {}).get("catalog"), "new": new["catalog"]}
		out["changed_lanes"] = sorted(set(out["changed_lanes"]) | {"Overall"})
	if "step_cards" in new and "step_cards" in (old or {}):
		out["step_cards"] = diff_step_cards(old["step_cards"], new["step_cards"])
		lane_of = {s["step_id"]: s["lane"] for s in new.get("steps", [])}
		lanes = set(out["changed_lanes"]) | {lane_of.get(sid) for sid in out["step_cards"]}
		out["changed_lanes"] = sorted(lane for lane in lanes if lane)
	return out


CARD_SECTIONS = (
	"fields", "doctype_changes", "rules", "buttons", "dynamic", "created", "notifications", "assignments", "webhooks",
	"user_permissions", "dimensions", "hooks", "print_formats",
)


def diff_step_cards(old: dict, new: dict) -> dict:
	"""step_id -> {added, removed}: frozen card items (one-line summaries) that differ; steps without change are left out.
	A step added to or removed from the design is reported by the steps section, not here."""
	out = {}
	for sid in sorted(old.keys() & new.keys()):
		before, after = _card_items(old[sid]), _card_items(new[sid])
		added = [after[k] for k in sorted(after.keys() - before.keys())]
		removed = [before[k] for k in sorted(before.keys() - after.keys())]
		if added or removed:
			out[sid] = {"added": added, "removed": removed}
	return out


def _card_items(card: dict) -> dict:
	items = {}
	for section in CARD_SECTIONS:
		for row in card.get(section) or []:
			items[f"{section}|{canonical(row)}"] = f"{section}: {_summary(row)}"
	for key in ("workflow", "custom_perms", "naming", "auto_repeat"):
		if card.get(key):
			items[f"{key}|{canonical(card[key])}"] = f"{key}: {canonical(card[key])[:120]}"
	return items


def _summary(row: dict) -> str:
	for key in ("label", "message", "name", "fieldname", "to_doctype", "handler", "property"):
		if row.get(key):
			return str(row[key])[:120]
	return canonical(row)[:120]


def _index(section: str, rows: list[dict]) -> dict[str, dict]:
	"""Key rows by identity; duplicates of one identity get an ordinal so none are lost."""
	out, seen = {}, {}
	for row in sorted(rows, key=canonical):
		base = "|".join(str(row.get(f)) for f in KEYS[section])
		seen[base] = seen.get(base, 0) + 1
		out[base if seen[base] == 1 else f"{base}#{seen[base]}"] = row
	return out


def _changed_lanes(old: dict | None, new: dict, added: dict, removed: dict, changed: dict) -> list[str]:
	lane_of = {s["step_id"]: s["lane"] for s in (old or {}).get("steps", [])}
	lane_of.update({s["step_id"]: s["lane"] for s in new.get("steps", [])})
	old_lane = {s["step_id"]: s["lane"] for s in (old or {}).get("steps", [])}
	req_lane = {r["req_id"]: r.get("lane") or "Overall" for r in (old or {}).get("requirements", []) + new.get("requirements", [])}
	lanes = set()
	for section in SECTIONS:
		rows = added[section] + removed[section]
		for c in changed[section]:
			rows += [c["old"], c["new"]]
		for row in rows:
			lanes |= _row_lanes(section, row, lane_of, old_lane, req_lane)
	return sorted(lane for lane in lanes if lane)


def _row_lanes(section: str, row: dict, lane_of: dict, old_lane: dict, req_lane: dict | None = None) -> set:
	if section in ("scope", "context", "settings", "outputs", "integrations", "migration"):
		return {"Overall"}
	if section == "requirements":
		return {row.get("lane") or "Overall"}
	if section == "gap_elements":
		return {(req_lane or {}).get(row["req_id"], "Overall")}
	if section == "tests":
		return {(req_lane or {}).get(row.get("req_id"), "Overall")}
	if section == "steps":
		return {row["lane"], old_lane.get(row["step_id"])}
	if section == "roles":
		return {row["lane"]}
	step_id = row["from"] if section == "connections" else row["step_id"]
	return {lane_of.get(step_id) or ("Overall" if step_id is None else None)}
