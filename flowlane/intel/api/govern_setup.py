"""Whitelisted endpoints behind the Process Intel setup page: capture, mining, user lanes, import sources, manual events."""

import json

import frappe
from frappe.utils import cint

from flowlane.intel.govern import capture, job
from flowlane.intel.govern.imports import import_csv
from flowlane.intel.govern.manual import add_manual_event as _add_manual_event
from flowlane.intel.graph.site_config import role_family
from flowlane.intel.signoff.stages import GOVERNED_STAGES

SETTINGS, LANE, SOURCE = "Intel Settings", "Intel User Lane", "Intel Import Source"
SETUP_ROLES = ("System Manager", "Intel Consultant")
LANE_FIELDS = ["name", "user", "lane", "company", "valid_from"]
UNMATCHED_SHOWN = 20


def _gate() -> None:
	frappe.only_for(SETUP_ROLES)


@frappe.whitelist()
def get_setup() -> dict:
	_gate()
	settings = frappe.get_cached_doc(SETTINGS)
	return {
		"settings": {k: settings.get(k) for k in ("enable_event_capture", "mining_schedule", "visibility_mode", "last_mined_at")},
		"mining": _summary(settings.last_mining_summary),
		"user_lanes": _user_lanes(),
		"lanes": known_lanes(),
		"import_sources": frappe.get_all(SOURCE, fields=["name", "title", "target_doctype", "match_field", "column_map", "last_import", "imported_count", "unmatched_count"], order_by="creation asc"),
		"companies": frappe.get_all("Company", pluck="name"),
		"doctypes": sorted(set(frappe.get_all("Intel Cycle Member", pluck="member_doctype"))),
	}


def _summary(raw: str | None) -> dict | None:
	try:
		s = json.loads(raw or "")
	except ValueError:
		return None
	cycles = s.get("cycles", {}).values()
	return {
		"full": s.get("full"),
		"duration_seconds": s.get("duration_seconds"),
		"events_backfilled": sum((s.get("backfill") or {}).get(k, 0) for k in ("created", "submitted", "cancelled", "amended")),
		"links": (s.get("links") or {}).get("created", 0),
		"cases": sum(c["cases"].get("cases", 0) for c in cycles),
		"exceptions_new": sum(c["checks"].get("exceptions_new", 0) for c in cycles),
	}


def _user_lanes() -> list:
	rows = frappe.get_all(LANE, fields=LANE_FIELDS, order_by="user asc")
	names = dict(frappe.get_all("User", filters={"name": ["in", [r.user for r in rows] or [""]]}, fields=["name", "full_name"], as_list=True))
	return [{**r, "full_name": names.get(r.user)} for r in rows]


def known_lanes() -> list[str]:
	"""Lanes named by the signed packs: what a user can be mapped to."""
	lanes: list = []
	for snapshot in frappe.get_all("Intel Signed Pack", filters={"status": ["in", ["Signed", "Superseded"]], "stage": ["in", GOVERNED_STAGES]}, pluck="snapshot"):
		snap = json.loads(snapshot)
		for lane in [s["lane"] for s in snap.get("steps", [])] + [r["lane"] for r in snap.get("roles", [])]:
			if lane and lane not in lanes:
				lanes.append(lane)
	return sorted(lanes)


@frappe.whitelist(methods=["POST"])
def set_capture(enabled) -> dict:
	_gate()
	frappe.db.set_single_value(SETTINGS, "enable_event_capture", 1 if cint(enabled) else 0)
	capture.clear_cache()
	return {"enabled": bool(cint(enabled))}


@frappe.whitelist(methods=["POST"])
def run_mining_now() -> dict:
	_gate()
	job.enqueue_mining()
	return {"queued": True}


@frappe.whitelist(methods=["POST"])
def run_backfill_now() -> dict:
	_gate()
	job.enqueue_mining(full=True)
	return {"queued": True, "full": True}


@frappe.whitelist(methods=["POST"])
def save_user_lane(doc) -> dict:
	_gate()
	doc = frappe.parse_json(doc)
	fields = {k: doc.get(k) or None for k in ("user", "lane", "company", "valid_from")}
	row = frappe.get_doc(LANE, doc["name"]) if doc.get("name") else frappe.new_doc(LANE)
	row.update(fields)
	row.save(ignore_permissions=True)
	return {"name": row.name}


@frappe.whitelist(methods=["POST"])
def delete_user_lane(name: str) -> None:
	_gate()
	frappe.delete_doc(LANE, name, ignore_permissions=True)


@frappe.whitelist()
def suggest_user_lanes() -> list[dict]:
	"""Enabled users without a lane, with the known lane that matches the family of one of their roles."""
	_gate()
	lanes = {lane.lower(): lane for lane in known_lanes()}
	mapped = set(frappe.get_all(LANE, pluck="user"))
	users = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User", "name": ["not in", [*mapped, "Administrator", "Guest"]]}, fields=["name", "full_name"])
	out = []
	for user in users:
		roles = frappe.get_all("Has Role", filters={"parent": user.name, "parenttype": "User"}, pluck="role")
		match = next((lanes[role_family(r).lower()] for r in sorted(roles) if role_family(r).lower() in lanes), None)
		out.append({"user": user.name, "full_name": user.full_name, "lane": match, "roles": sorted(roles)})
	return sorted(out, key=lambda r: (r["lane"] is None, r["user"]))


@frappe.whitelist(methods=["POST"])
def save_import_source(doc) -> dict:
	_gate()
	doc = frappe.parse_json(doc)
	column_map = doc.get("column_map")
	if isinstance(column_map, str):
		column_map = frappe.parse_json(column_map)  # throws on bad JSON
	row = frappe.get_doc(SOURCE, doc["name"]) if doc.get("name") else frappe.new_doc(SOURCE)
	row.update({"title": doc.get("title"), "target_doctype": doc.get("target_doctype"), "match_field": doc.get("match_field"), "column_map": json.dumps(column_map or {})})
	row.save(ignore_permissions=True)
	return {"name": row.name}


@frappe.whitelist(methods=["POST"])
def upload_import(source: str, file_url: str) -> dict:
	_gate()
	file = frappe.db.get_value("File", {"file_url": file_url}, ["owner"], as_dict=True)
	if not file or (file.owner != frappe.session.user and "System Manager" not in frappe.get_roles()):
		frappe.throw(frappe._("File not found"), frappe.PermissionError)
	result = import_csv(source, file_url)
	return {"imported": result["imported"], "unmatched_count": len(result["unmatched"]), "unmatched": result["unmatched"][:UNMATCHED_SHOWN]}


@frappe.whitelist(methods=["POST"])
def add_manual_event(ref_doctype: str, ref_name: str, note: str = "", ts: str | None = None, lane: str | None = None, channel: str | None = None) -> dict:
	_gate()
	if ref_doctype not in set(frappe.get_all("Intel Cycle Member", pluck="member_doctype")):
		frappe.throw(frappe._("{0} is not part of a mapped cycle").format(ref_doctype))
	if not frappe.db.exists(ref_doctype, ref_name):
		frappe.throw(frappe._("{0} {1} does not exist").format(ref_doctype, ref_name))
	return {"name": _add_manual_event(ref_doctype, ref_name, note or None, ts or None, lane or None, channel or None)}
