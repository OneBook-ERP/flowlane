# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Status-based steps (E3): a document's statuses are nodes, its status moves are transitions.

A status-logged DocType is described by one row of `catalog/seed/status_logs.json` (status field, status records and
their order, the log child table and its from / to / date / user columns). A cycle member row flagged `status_flow` turns
each status into a node `DocType·status` (nodes.py). Moves are read from the log when cases are built; they are never
stored as Doc Links or Intel Events.

Walk of one document (`walks`): the first log row's `from` at its from-date (else the creation) by the owner, then each
row's `to` at its to-date by its user. A gap in the chain (row n `to` != row n+1 `from`) or a current status that differs
from the last logged one adds an unlogged visit (user unknown): CRM's convert_to_deal sets Qualified with db_set.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import frappe

SPEC_FILE = Path(__file__).parent / "catalog" / "seed" / "status_logs.json"
KIND = "Status Change"
TERMINAL_TYPES = ("Won", "Lost")
START_TYPES = ("Open",)


@dataclass(frozen=True)
class Visit:
	status: str
	ts: object
	user: str | None
	logged: bool


def spec(doctype: str) -> dict | None:
	"""The log spec of a DocType, when the DocType, its status records and its log table exist on this site."""
	row = _specs().get(doctype)
	if not row or not all(frappe.db.exists("DocType", d) for d in (doctype, row["status_doctype"], row["log_table"])):
		return None
	return row


def specs() -> list[dict]:
	return [row for row in _specs().values() if spec(row["doctype"])]


def statuses(doctype: str) -> list[dict]:
	"""[{name, position, type}] of the DocType's status records in their configured order."""
	row = spec(doctype)
	if not row:
		return []
	order, kind = row["order_field"], row["type_field"]
	rows = frappe.get_all(row["status_doctype"], fields=["name", order, kind], order_by=f"{order} asc, name asc")
	return [frappe._dict(name=r.name, position=r[order], type=r[kind]) for r in rows]


def walks(doctype: str, names) -> dict:
	"""{name: [Visit]} for the given documents (one query on the documents, one on the log)."""
	row = spec(doctype)
	names = list(names)
	if not row or not names:
		return {}
	docs, logs = {}, {}
	for chunk in _chunks(names):
		for d in frappe.get_all(
			doctype,
			filters={"name": ["in", chunk]},
			fields=["name", "creation", "modified", "owner", "modified_by", row["status_field"]],
			limit_page_length=0,
		):
			docs[d.name] = d
		for r in _log_rows(row, doctype, chunk):
			logs.setdefault(r.parent, []).append(r)
	return {name: _walk(doc, logs.get(name, []), row["status_field"]) for name, doc in docs.items()}


def moves(visits: list) -> list[tuple]:
	"""Consecutive (previous, next) visit pairs whose status differs."""
	return [(a, b) for a, b in zip(visits, visits[1:], strict=False) if a.status != b.status]


def at(visits: list, ts) -> str | None:
	"""The status in force at `ts`: the last logged visit entered at or before it (else the entry status). Unlogged visits
	have no reliable time (`modified` moves with any later edit), so they never decide a link's source status."""
	if not visits:
		return None
	current = visits[0].status
	for visit in visits[1:]:
		if ts is None or visit.ts is None or visit.ts > ts:
			break
		if visit.logged:
			current = visit.status
	return current


def status_types(doctype: str) -> dict:
	return {s.name: s.type for s in statuses(doctype)}


def node_status(doctype: str | None, value: str | None) -> dict | None:
	"""{position, type} of a status step (design / pack graphs, for the layout); None for any other step."""
	if not (doctype and value and spec(doctype)):
		return None
	cache = getattr(frappe.local, "intel_status_records", None)
	if cache is None:
		cache = frappe.local.intel_status_records = {}
	if doctype not in cache:
		cache[doctype] = {s.name: {"position": s.position, "type": s.type} for s in statuses(doctype)}
	return cache[doctype].get(value)


# ---------------------------------------------------------------- internals


@lru_cache(maxsize=1)
def _specs() -> dict:
	return {row["doctype"]: row for row in json.loads(SPEC_FILE.read_text())}


def _log_rows(row: dict, doctype: str, names: list) -> list:
	cols = {k: row[k] for k in ("from_field", "to_field", "from_date_field", "to_date_field", "user_field")}
	return frappe.db.sql(
		f"""select parent, `{cols['from_field']}` as s_from, `{cols['to_field']}` as s_to,
		`{cols['from_date_field']}` as from_date, `{cols['to_date_field']}` as to_date, `{cols['user_field']}` as user
		from `tab{row['log_table']}` where parenttype = %s and parent in %s order by parent, idx""",
		(doctype, tuple(names)),
		as_dict=True,
	)


def _walk(doc, rows: list, field: str) -> list:
	current = doc.get(field)
	visits: list = []
	for r in rows:
		if r.s_from and not visits:
			visits.append(Visit(r.s_from, r.from_date or doc.creation, doc.owner, True))
		elif r.s_from and r.s_from != visits[-1].status:
			visits.append(Visit(r.s_from, r.from_date, None, False))
		if r.s_to:
			visits.append(Visit(r.s_to, r.to_date, r.user, True))
	if not visits:
		return [Visit(current, doc.creation, doc.owner, False)] if current else []
	if current and current != visits[-1].status:
		visits.append(Visit(current, doc.modified, None, False))
	return visits


def _chunks(names: list, size: int = 1000):
	for i in range(0, len(names), size):
		yield names[i : i + size]
