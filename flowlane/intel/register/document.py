"""Document views generated from the requirement model (standard §3, Plan 11 Task 5).

`document_model(map, view, pack=None)` returns the numbered sections of the client or builder view. Pinned to a stage-A
pack, the client view reads only frozen snapshots (that A and its latest B, Signed or In Review); without a pack it is a
live draft built from unsaved snapshots (`meta.draft`). The builder view is always live: it adds what the client never
signs (§8 solution design, proposal basis, needs, approval, touch points, element status) and the decision log (§14).
"""

import json
from dataclasses import dataclass

import frappe
from frappe.utils import format_datetime, now_datetime

from flowlane.intel.register import fixtypes, sections
from flowlane.intel.register.requirement import effort_share
from flowlane.intel.register.sections import BUILDERS, PLACEHOLDER, SECTIONS, VIEW_SECTIONS, builder
from flowlane.intel.signoff import stages
from flowlane.intel.signoff.diff import _card_items

PACK = "Intel Signed Pack"
VIEWS = tuple(VIEW_SECTIONS)
PACK_FIELDS = ["name", "process_map", "stage", "version", "status", "content_hash", "effective_from", "app_versions", "snapshot", "base_pack"]


@dataclass
class DocContext:
	map: str
	view: str
	a_snap: dict | None
	b_snap: dict | None
	live: bool
	pack_a: dict | None
	pack_b: dict | None
	notes: list | None = None


def document_model(map: str, view: str, pack: str | None = None) -> dict:
	if view not in VIEWS:
		frappe.throw(frappe._("Unknown view {0}").format(view))
	if view == "builder" and pack:
		frappe.throw(frappe._("The builder view is always live; it cannot be pinned to a signed pack"))
	ctx = _pinned(map, view, pack) if pack else _live(map, view)
	out = []
	for no in VIEW_SECTIONS[view]:
		s = sections.BY_NO[no]
		fn = BUILDERS.get(s.key)
		content = fn(ctx) if fn else None
		built = content is not None
		out.append(
			{
				"no": s.no,
				"key": s.key,
				"title": s.title,
				"signed_in": s.signed_in,
				"built": built,
				"content": content if built else {"built": False, "note": PLACEHOLDER},
			}
		)
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_company", "map_title"], as_dict=True)
	return {
		"meta": {
			"map": map,
			"view": view,
			"cycle": m.intel_cycle,
			"company": m.intel_company,
			"title": f"{m.intel_cycle} · {m.intel_company}",
			"draft": ctx.live,
			"pack_a": _pack_meta(ctx.pack_a),
			"pack_b": _pack_meta(ctx.pack_b),
			"notes": ctx.notes or [],
			"generated_on": str(now_datetime()),
		},
		"sections": out,
	}


def _pack_row(name: str | None) -> dict | None:
	if not name:
		return None
	row = frappe.db.get_value(PACK, name, PACK_FIELDS, as_dict=True)
	return dict(row) if row else None


def _pack_meta(row: dict | None) -> dict | None:
	if not row:
		return None
	return {k: row.get(k) for k in ("name", "stage", "version", "status", "content_hash", "effective_from")}


def _pinned(map: str, view: str, pack: str) -> DocContext:
	row = _pack_row(pack)
	if not row or row["process_map"] != map:
		frappe.throw(frappe._("Pack {0} is not a pack of this design").format(pack))
	if row["stage"] == "B":
		pack_b, pack_a = row, _pack_row(row["base_pack"])
	else:
		pack_a = row
		later = frappe.get_all(
			PACK,
			filters={"base_pack": row["name"], "stage": "B", "status": ["in", ["Signed", "In Review"]]},
			pluck="name",
			order_by="creation desc",
			limit=1,
		)
		pack_b = _pack_row(later[0]) if later else None
	return DocContext(
		map, view, json.loads(pack_a["snapshot"]) if pack_a else None, json.loads(pack_b["snapshot"]) if pack_b else None, False, pack_a, pack_b
	)


def _live(map: str, view: str) -> DocContext:
	from flowlane.intel.signoff.snapshot import build_snapshot
	from flowlane.intel.stepcard.card import StepCardError

	notes = []
	try:
		a_snap = build_snapshot(map, stage="A")
	except StepCardError as e:
		notes.append(str(e))
		a_snap = build_snapshot(map, schema=1)
	latest_a = stages.latest_signed_a(map)
	b_snap = build_snapshot(map, stage="B", base_hash=latest_a.content_hash if latest_a else None)
	in_force = _pack_row(latest_a.name) if latest_a else None
	latest_b = frappe.get_all(
		PACK, filters={"process_map": map, "stage": "B", "status": "Signed"}, pluck="name", order_by="effective_from desc, creation desc", limit=1
	)
	return DocContext(map, view, a_snap, b_snap, True, in_force, _pack_row(latest_b[0]) if latest_b else None, notes)


# ---------------------------------------------------------------- section builders


@builder("control")
def _control(ctx: DocContext) -> dict:
	packs = [p for p in (ctx.pack_a, ctx.pack_b) if p]
	versions = frappe.get_all(
		PACK,
		filters={"process_map": ctx.map, "status": ["in", ["Signed", "Superseded", "In Review"]]},
		fields=["name", "stage", "version", "status", "effective_from", "content_hash"],
		order_by="creation asc",
	)
	if not ctx.live:  # pinned: the change log stops at the pinned packs
		last = max(frappe.db.get_value(PACK, p["name"], "creation") for p in packs)
		versions = [v for v in versions if frappe.db.get_value(PACK, v.name, "creation") <= last]
	apps = json.loads(ctx.pack_a["app_versions"]) if ctx.pack_a and ctx.pack_a.get("app_versions") else None
	if ctx.live or not apps:
		from flowlane.intel.signoff.pack import app_versions

		apps = app_versions() if ctx.live else apps
	return {
		"packs": [{**_pack_meta(p), "label": stages.STAGE_LABELS.get(p["stage"] or "Full"), "signatories": _signatories(p["name"])} for p in packs],
		"app_versions": apps or {},
		"change_log": [
			{"stage": v.stage, "version": v.version, "status": v.status, "effective": _date(v.effective_from), "hash": (v.content_hash or "")[:12]}
			for v in versions
		],
		"a_hash": (ctx.pack_a or {}).get("content_hash"),
		"b_hash": (ctx.pack_b or {}).get("content_hash"),
	}


def _signatories(pack: str) -> list[dict]:
	rows = frappe.get_all(
		"Intel Signatory", filters={"parent": pack, "parenttype": PACK}, fields=["scope", "user", "full_name", "designation", "status", "acted_on"], order_by="idx asc"
	)
	return [{"scope": r.scope, "name": r.full_name or r.user, "designation": r.designation, "status": r.status, "date": _date(r.acted_on)} for r in rows]


def _date(value) -> str:
	return format_datetime(value, "dd MMM yyyy") if value else ""


@builder("context")
def _context(ctx: DocContext) -> dict | None:
	if not ctx.a_snap or "context" not in ctx.a_snap:
		return {"items": {}, "note": "This version was signed before the business context was part of the pack."}
	items = sorted(ctx.a_snap["context"], key=lambda c: (c.get("sequence") or 0, c["text"]))
	return {"items": {kind: [c for c in items if c["kind"] == kind] for kind in ("Why", "Outcome", "Pain point")}}


@builder("scope")
def _scope(ctx: DocContext) -> dict:
	snap = ctx.a_snap or {}
	groups: dict = {}
	for s in snap.get("scope", []):
		groups.setdefault(s["kind"], []).append(s["text"])
	return {"company": snap.get("company"), "variants": snap.get("variants", []), "items": groups}


def _steps(snap: dict) -> list[dict]:
	return sorted(snap.get("steps", []), key=lambda s: (s.get("step_code") or "~", s["name"]))


@builder("flow")
def _flow(ctx: DocContext) -> dict:
	snap = ctx.a_snap or {}
	names = {s["step_id"]: s["name"] for s in snap.get("steps", [])}
	return {
		"steps": [
			{"step_code": s.get("step_code"), "name": s["name"], "lane": s["lane"], "doctype": s.get("doctype"), "state": s["intel_state"]}
			for s in _steps(snap)
		],
		"deviations": [
			{"from": names.get(c["from"], c["from"]), "to": names.get(c["to"], c["to"]), "label": c.get("label") or c.get("variant")}
			for c in snap.get("connections", [])
			if c.get("intel_state") in ("Deviation", "Manual")
		],
	}


@builder("step_cards")
def _step_cards(ctx: DocContext) -> dict:
	snap = ctx.a_snap or {}
	cards = snap.get("step_cards")
	if cards is None:
		return {"steps": [], "note": "This version was signed before step cards were frozen into packs."}
	out = []
	for s in _steps(snap):
		card = cards.get(s["step_id"])
		if card:
			items = sorted(_card_items(card).values())
			out.append({"step_code": s.get("step_code"), "name": s["name"], "lane": s["lane"], "items": items[:40], "more": max(len(items) - 40, 0)})
	return {"steps": out}


@builder("settings")
def _settings(ctx: DocContext) -> dict:
	snap = ctx.a_snap or {}
	names = {s["step_id"]: s["name"] for s in snap.get("steps", [])}
	return {
		"rules": [
			{"step": names.get(r["step_id"]) or "Whole process", "type": r.get("rule_type"), "text": r.get("plain_text")}
			for r in sorted(snap.get("rules", []), key=lambda r: (names.get(r["step_id"]) or "", r.get("plain_text") or ""))
		],
		"gates": [{"gate": g["gate"], "from": g["from"], "to": g["to"], "open": g["open"], "effect": g.get("effect")} for g in snap.get("gates", [])],
		"note": "Settings inventory: not in scope of this version",
	}


@builder("roles")
def _roles(ctx: DocContext) -> dict:
	by_lane: dict = {}
	for r in sorted((ctx.a_snap or {}).get("roles", []), key=lambda r: (r["lane"] or "", r["doctype_name"], r["action"])):
		by_lane.setdefault(r["lane"] or "—", []).append({"doctype": r["doctype_name"], "action": r["action"], "roles": r.get("frappe_roles")})
	return {"lanes": by_lane}


def element_line(e: dict) -> str:
	return f"{e['gap_id'].rsplit('-', 1)[-1]} · {e['behaviour']} — {e.get('fix_type') or '?'} · {e.get('tier') or '?'} · {e.get('size') or '?'}"


@builder("register")
def _register(ctx: DocContext) -> dict:
	snap = ctx.b_snap
	if not snap:
		return {"rows": [], "note": "Stage B (the requirement register) is not signed yet for this version."}
	by_req: dict = {}
	for e in sorted(snap.get("gap_elements", []), key=lambda e: _gap_no(e["gap_id"])):
		by_req.setdefault(e["req_id"], []).append(e)
	rows, counts, effort = [], {}, []
	for r in sorted(snap.get("requirements", []), key=lambda r: r["req_id"]):
		els = by_req.get(r["req_id"], [])
		counts[r["disposition"]] = counts.get(r["disposition"], 0) + 1
		if r["disposition"] not in ("Rejected", "Parked"):
			effort += [{"moscow": r["moscow"], "size": e.get("size")} for e in els]
		rows.append(
			{
				**r,
				"elements": [
					{"gap_id": e["gap_id"], "line": element_line(e), "solution_note": e.get("solution_note"), "fix_label": fixtypes.FIX_TYPES[e["fix_type"]].label if e.get("fix_type") in fixtypes.FIX_TYPES else ""}
					for e in els
				],
			}
		)
	return {"rows": rows, "counts": counts, "effort_share": effort_share(effort), "base_hash": snap.get("base_hash")}


def _gap_no(gap_id: str) -> tuple:
	head, _, n = gap_id.rpartition("-G")
	return (head, int(n) if n.isdigit() else 0)


@builder("solution")
def _solution(ctx: DocContext) -> dict | None:
	if ctx.view != "builder":
		return None
	rows = frappe.get_all(
		"Intel Gap",
		filters={"process_map": ctx.map, "requirement": ["is", "set"]},
		fields=["name", "gap_id", "requirement", "title", "fix_type", "tier", "size", "status", "design_notes", "needs", "proposed_fix_type", "proposal_basis", "approval_status", "approved_by", "approved_on", "approval_comment", "map_step", "solution_note", "business_reason"],
	)
	out = []
	for g in sorted(rows, key=lambda g: _gap_no(g.gap_id or "")):
		out.append(
			{
				"gap_id": g.gap_id,
				"req_id": g.requirement,
				"behaviour": g.title,
				"fix_type": g.fix_type,
				"tier": g.tier,
				"size": g.size,
				"status": g.status,
				"design_notes": g.design_notes,
				"needs": json.loads(g.needs) if g.needs else [],
				"proposed_fix_type": g.proposed_fix_type,
				"proposal_basis": (g.proposal_basis or "").splitlines(),
				"approval": {"status": g.approval_status, "by": g.approved_by, "on": _date(g.approved_on), "comment": g.approval_comment},
				"touch_points": touch_points(g),
				"solution_note": g.solution_note,
			}
		)
	return {"elements": out}


def touch_points(gap) -> dict:
	"""What a gap element's build will touch: the step DocType, its child tables, and that DocType's current
	customisations (from its step card)."""
	doctype = gap.get("map_step") and frappe.db.get_value("Flowlane Map Step", gap["map_step"], "erpnext_doctype")
	if not doctype or not frappe.db.exists("DocType", doctype):
		return {"doctype": None, "child_tables": [], "customisations": []}
	from flowlane.intel.stepcard import card

	meta = frappe.get_meta(doctype)
	try:
		items = card.customisations(card.get_card(doctype))
	except Exception:
		items = []
	return {
		"doctype": doctype,
		"child_tables": sorted({f.options for f in meta.get_table_fields()}),
		"customisations": [f"{i['kind']}: {i['label']}" for i in items],
	}


@builder("raid")
def _raid(ctx: DocContext) -> dict | None:
	if ctx.view != "builder":
		return None
	rows = frappe.get_all(
		"Intel Decision", filters={"process_map": ctx.map}, fields=["name", "kind", "text", "decided_on", "owner_user", "status"], order_by="decided_on desc, creation desc"
	)
	return {"items": [{**r, "decided_on": str(r.decided_on) if r.decided_on else None} for r in rows]}
