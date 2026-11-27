"""Structural diff between two pack snapshots, plus the set of lanes whose content changed."""

from flowlane.intel.signoff.snapshot import canonical

SECTIONS = ("steps", "connections", "rules", "roles", "gaps", "scope")
# identity of a row within its section; remaining fields are the "content" that can change
KEYS = {
	"steps": ("step_id",),
	"connections": ("from", "to", "kind", "transition", "variant"),
	"rules": ("step_id", "rule_type", "rule_field", "rule_op", "plain_text"),
	"roles": ("lane", "doctype_name", "action"),
	"gaps": ("step_id", "gap_type", "title"),
	"scope": ("kind", "text"),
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
	return {
		"added": added,
		"removed": removed,
		"changed": changed,
		"changed_lanes": _changed_lanes(old, new, added, removed, changed),
	}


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
	lanes = set()
	for section in SECTIONS:
		rows = added[section] + removed[section]
		for c in changed[section]:
			rows += [c["old"], c["new"]]
		for row in rows:
			lanes |= _row_lanes(section, row, lane_of, old_lane)
	return sorted(lane for lane in lanes if lane)


def _row_lanes(section: str, row: dict, lane_of: dict, old_lane: dict) -> set:
	if section == "scope":
		return {"Overall"}
	if section == "steps":
		return {row["lane"], old_lane.get(row["step_id"])}
	if section == "roles":
		return {row["lane"]}
	step_id = row["from"] if section == "connections" else row["step_id"]
	return {lane_of.get(step_id) or ("Overall" if step_id is None else None)}
