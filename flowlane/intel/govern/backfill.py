"""Backfill Intel Events for existing documents of every cycle member doctype."""

import json

import frappe

from flowlane.intel.govern.capture import _lane_for

_EVENTS = ("Created", "Submitted", "Cancelled", "Amended")


def run_backfill(since: str | None = None) -> dict:
	"""Idempotent: a document gets at most one Created/Amended/Submitted/Cancelled event, whoever recorded it."""
	stats = {"created": 0, "submitted": 0, "cancelled": 0, "amended": 0, "skipped": 0}
	for doctype in sorted(set(frappe.get_all("Intel Cycle Member", pluck="member_doctype"))):
		if frappe.db.exists("DocType", doctype) and not frappe.get_meta(doctype).istable:
			_backfill_doctype(doctype, since, stats)
	return stats


def _backfill_doctype(doctype: str, since, stats: dict) -> None:
	meta = frappe.get_meta(doctype)
	fields = ["name", "creation", "modified", "owner", "modified_by", "docstatus"]
	for optional in ("company", "amended_from"):
		if meta.has_field(optional):
			fields.append(optional)
	filters = {"modified": [">=", since]} if since else {}
	rows = frappe.get_all(doctype, filters=filters, fields=fields, limit_page_length=0)
	if not rows:
		return
	present = _present(doctype)
	versions = _status_versions(doctype, [r.name for r in rows if r.docstatus in (1, 2)])
	for row in rows:
		for event, ts, user, quality in _events_for(row, versions):
			if (row.name, event) in present:
				stats["skipped"] += 1
				continue
			_insert(doctype, row, event, ts, user, quality)
			present.add((row.name, event))
			stats[event.lower()] += 1


def _events_for(row, versions: dict):
	yield ("Amended" if row.get("amended_from") else "Created"), row.creation, row.owner, "Exact"
	if row.docstatus not in (1, 2):
		return
	v = versions.get(row.name, {})
	if (1,) in v:
		yield "Submitted", v[(1,)][0], v[(1,)][1], "Exact"
	else:  # no Version row: Approx (also for cancelled documents, whose submit time is unknown)
		yield "Submitted", row.modified, row.modified_by, "Approx"
	if row.docstatus == 2:
		if (2,) in v:
			yield "Cancelled", v[(2,)][0], v[(2,)][1], "Exact"
		else:
			yield "Cancelled", row.modified, row.modified_by, "Approx"


def _present(doctype: str) -> set:
	rows = frappe.get_all(
		"Intel Event",
		filters={"ref_doctype": doctype, "event": ["in", list(_EVENTS)]},
		fields=["ref_name", "event"],
		limit_page_length=0,
	)
	return {(r.ref_name, r.event) for r in rows}


def _status_versions(doctype: str, names: list) -> dict:
	"""{docname: {(1,): (ts, user), (2,): (ts, user)}} from Version rows where docstatus went 0->1 / 1->2 (earliest wins)."""
	out: dict = {}
	rows = []
	for i in range(0, len(names), 1000):
		rows += frappe.db.sql(
			"""select docname, creation, owner, data from `tabVersion`
			where ref_doctype = %s and docname in %s and data like %s order by creation asc""",
			(doctype, tuple(names[i : i + 1000]), '%"docstatus"%'),
			as_dict=True,
		)
	for r in rows:
		try:
			changed = json.loads(r.data).get("changed") or []
		except (TypeError, ValueError):
			continue
		for change in changed:
			if change[0] != "docstatus":
				continue
			if change[1:3] == [0, 1]:
				out.setdefault(r.docname, {}).setdefault((1,), (r.creation, r.owner))
			elif change[1:3] == [1, 2]:
				out.setdefault(r.docname, {}).setdefault((2,), (r.creation, r.owner))
	return out


def _insert(doctype, row, event, ts, user, quality) -> None:
	company = row.get("company")
	try:
		frappe.get_doc(
			{
				"doctype": "Intel Event",
				"ref_doctype": doctype,
				"ref_name": row.name,
				"company": company,
				"event": event,
				"ts": ts,
				"user": user,
				"lane": _lane_for(user, company),
				"ts_quality": quality,
				"source": "System",
				"note": "backfill",
			}
		).insert(ignore_permissions=True)
	except frappe.UniqueValidationError:
		pass
