"""Whitelisted endpoints behind the Signed Process Pack review page."""

import json

import frappe
from frappe.utils.file_manager import save_file

from flowlane.intel import nodes, status
from flowlane.intel.api import design as design_api
from flowlane.intel.api.design import READ_ROLES
from flowlane.intel.api.scope import allowed_companies
from flowlane.intel.design.generate import NEW, START_ID
from flowlane.intel.signoff import pack as pack_module
from flowlane.intel.signoff import stages
from flowlane.intel.signoff.pdf import render_pack_pdf
from flowlane.intel.signoff.snapshot import build_snapshot, lane_hashes

PACK = pack_module.PACK
LIST_FIELDS = ["name", "process_map", "cycle", "company", "version", "status", "stage", "content_hash", "effective_from", "submitted_by", "submitted_on"]
OPEN_STATES = ("Pending",)
FINAL_STATES = ("Signed", "Superseded")


def _can_read() -> None:
	frappe.only_for(READ_ROLES + ("Lane Manager",))


@frappe.whitelist()
def list_packs(map: str | None = None) -> list[dict]:
	_can_read()
	filters = {"process_map": map} if map else {}
	allowed = allowed_companies()
	if allowed is not None:
		filters["company"] = ["in", allowed or [""]]
	return frappe.get_list(PACK, filters=filters, fields=LIST_FIELDS, order_by="creation desc")


@frappe.whitelist()
def get_pack(pack: str) -> dict:
	_can_read()
	doc = _readable_pack(pack)
	snap = json.loads(doc.snapshot)
	base = _base_snapshot(doc)
	return {
		"pack": {f: doc.get(f) for f in LIST_FIELDS + ["previous_pack", "pdf", "base_pack"]},
		"stage_label": stages.STAGE_LABELS.get(doc.stage or "Full"),
		"app_versions": json.loads(doc.app_versions) if doc.app_versions else None,
		"base": frappe.db.get_value(PACK, doc.base_pack, ["name", "version", "status"], as_dict=True) if doc.base_pack else None,
		"snapshot": snap,
		"graph": snapshot_graph(base or snap),
		"step_names": {s["step_id"]: s["name"] for s in (base or snap).get("steps", [])},
		"signatories": [_signatory(r) for r in doc.signatories],
		"my_scopes": _my_scopes(doc),
		"can_withdraw": doc.status == "In Review" and bool(set(frappe.get_roles()) & set(pack_module.CONSULTANT_ROLES)),
		"diff": json.loads(doc.change_summary) if doc.change_summary else None,
		"status_drift": status_drift(snap, doc.effective_from or doc.creation),
		"versions": frappe.get_list(
			PACK,
			filters={"cycle": doc.cycle, "company": doc.company, "stage": ["in", pack_module.stage_group(doc.stage)]},
			fields=["name", "version", "status", "stage"],
			order_by="creation desc",
		),
	}


def _base_snapshot(doc) -> dict | None:
	"""A stage-B pack draws the flow of the A it was signed on."""
	if doc.stage != "B" or not doc.base_pack:
		return None
	stored = frappe.db.get_value(PACK, doc.base_pack, "snapshot")
	return json.loads(stored) if stored else None


def status_drift(snap: dict, signed_at=None) -> list[str]:
	"""Status records (E3) changed since signing: statuses the pack names that no longer exist (renamed or deleted: their
	moves are noted, not checked) and statuses created after `signed_at` that the pack lacks (moves into them are Path
	exceptions until the design is re-signed). Older undesigned statuses (Junk, Converted) are a design choice, not drift."""
	out = []
	for doctype in sorted({s["doctype"] for s in snap.get("steps", []) if s.get("doctype") and s.get("subtype")}):
		row = status.spec(doctype)
		if not row:
			continue
		named = {s["subtype"] for s in snap["steps"] if s.get("doctype") == doctype and s.get("subtype")}
		current = {r.name for r in status.statuses(doctype)}
		gone = sorted(named - current)
		added = sorted(_created_after(row["status_doctype"], signed_at) - named) if signed_at else []
		if gone:
			out.append(f"{doctype} statuses changed since signing: {', '.join(gone)} no longer exist (renamed or deleted); re-sign the design")
		if added:
			out.append(f"{doctype} statuses added since signing: {', '.join(added)} are not in this design; re-sign to include them")
	return out


def _created_after(status_doctype: str, at) -> set:
	return set(frappe.get_all(status_doctype, filters={"creation": [">", at]}, pluck="name"))


def _readable_pack(pack: str):
	doc = frappe.get_doc(PACK, pack)
	doc.check_permission("read")
	allowed = allowed_companies()
	if allowed is not None and doc.company not in allowed:
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
	return doc


def _signatory(row) -> dict:
	keys = ("scope", "user", "full_name", "designation", "status", "acted_on", "comment", "carried_from")
	return {k: row.get(k) for k in keys}


def _my_scopes(doc) -> list[str]:
	if doc.status != "In Review":
		return []
	return [r.scope for r in doc.signatories if r.user == frappe.session.user and r.status in OPEN_STATES]


@frappe.whitelist()
def prepare_submit(map: str, stage: str = "A") -> dict:
	"""What the submit dialog needs: scopes to sign, defaults from the previous version of the stage group, eligible
	approvers, and for stage B its blockers (the dialog keeps Submit disabled while any exist)."""
	frappe.only_for(pack_module.CONSULTANT_ROLES)
	group = pack_module.stage_group(stage)
	blockers = []
	if stage == "B":
		snap = build_snapshot(map, stage="B", base_hash=None)  # lanes only: the base does not add or remove a scope
		blockers = stages.stage_b_blockers(map)
		empty = not snap["requirements"]
	else:
		snap = build_snapshot(map, schema=1)  # lanes only: step cards do not add or remove a scope
		blockers = stages.stage_a_blockers(map)
		empty = not snap["steps"]
	scopes = list(lane_hashes(snap))
	previous = frappe.db.get_value(
		PACK, {"process_map": map, "status": ["in", ["Signed", "In Review", "Superseded"]], "stage": ["in", group]}, "name", order_by="creation desc"
	)
	defaults = {}
	if previous:
		rows = frappe.get_all("Intel Signatory", filters={"parent": previous, "parenttype": PACK}, fields=["scope", "user", "designation"])
		defaults = {r.scope: {"user": r.user, "designation": r.designation} for r in rows}
	return {
		"scopes": scopes,
		"defaults": defaults,
		"approvers": _approvers(),
		"in_review": frappe.db.get_value(PACK, {"process_map": map, "status": "In Review", "stage": ["in", group]}, "name"),
		"empty": empty,
		"stage": stage,
		"blockers": blockers,
	}


def _approvers() -> list[dict]:
	users = frappe.get_all("Has Role", filters={"role": pack_module.APPROVER_ROLE, "parenttype": "User"}, pluck="parent")
	return frappe.get_all(
		"User",
		filters={"name": ["in", [*users, "Administrator"]], "enabled": 1, "user_type": "System User"},
		fields=["name", "full_name"],
		order_by="full_name asc",
	)


@frappe.whitelist(methods=["POST"])
def submit_for_review(map: str, signatories, diagram_svg: str = "", js_unread_reason: str = "", stage: str = "A") -> str:
	if isinstance(signatories, str):
		signatories = json.loads(signatories)
	# The diagram is rebuilt from an allowlist inside submit_for_review and again in the pack's validate.
	return pack_module.submit_for_review(map, signatories, diagram_svg, js_unread_reason, stage)


@frappe.whitelist(methods=["POST"])
def act(pack: str, scope: str, decision: str, comment: str = "") -> dict:
	_can_read()
	return pack_module.act(pack, scope, decision, comment)


@frappe.whitelist(methods=["POST"])
def withdraw(pack: str) -> None:
	pack_module.withdraw(pack)


@frappe.whitelist(methods=["POST"])
def download_pdf(pack: str) -> None:
	"""Sends the PDF as a file download."""
	_can_read()
	doc = _readable_pack(pack)
	name = f"signed-pack-{doc.cycle}-v{doc.version}.pdf"
	frappe.local.response.update(filename=name, filecontent=_pdf_bytes(doc, name), type="download")


def _pdf_bytes(doc, name: str) -> bytes:
	"""A signed pack never changes, so its PDF is rendered once and kept; any other pack is streamed, never stored."""
	if doc.status not in FINAL_STATES:
		return render_pack_pdf(doc.name)
	stored = frappe.db.get_value(PACK, doc.name, "pdf", for_update=True)  # serialise first renders
	file = stored and frappe.db.get_value("File", {"file_url": stored, "attached_to_doctype": PACK, "attached_to_name": doc.name})
	if file:
		return frappe.get_doc("File", file).get_content()
	content = render_pack_pdf(doc.name)
	saved = save_file(name, content, PACK, doc.name, is_private=1)
	frappe.db.set_value(PACK, doc.name, "pdf", saved.file_url, update_modified=False)
	return content


# ---------------------------------------------------------------- snapshot to diagram graph


def snapshot_graph(snap: dict) -> dict:
	"""A graph shaped like get_design's, built from the frozen snapshot, so the page reuses CycleDiagram."""
	node_ids = _node_ids(snap.get("steps", []))
	gap_count = {}
	for gap in snap.get("gaps", []):
		gap_count[gap["step_id"]] = gap_count.get(gap["step_id"], 0) + 1
	nodes = [_node(s, node_ids[s["step_id"]], gap_count.get(s["step_id"], 0)) for s in snap.get("steps", [])]
	names = _variant_names(snap["cycle"])
	edges = [_edge(i, c, node_ids, names) for i, c in enumerate(snap.get("connections", [])) if c["from"] in node_ids and c["to"] in node_ids]
	lanes = []
	for node in nodes:
		if node["lane"] not in lanes:
			lanes.append(node["lane"])
	return {"cycle": snap["cycle"], "lanes": lanes, "nodes": nodes, "edges": edges, "stubs": [], "related": [], "variants": [], "notes": []}


def _variant_names(cycle: str) -> dict:
	rows = frappe.get_all("Intel Variant", filters={"cycle": cycle}, fields=["name", "variant_name"])
	return {r.name: r.variant_name for r in rows}


def _node_ids(steps: list[dict]) -> dict:
	ids, taken = {}, set()
	for s in steps:
		if s["step_id"] == START_ID:
			node_id = NEW
		elif s["intel_state"] == "Manual" or not s["doctype"]:
			node_id = f"manual:{s['step_id']}"
		else:
			node_id = nodes.node_id(s["doctype"], s.get("subtype"))
		if node_id in taken:
			node_id = f"{node_id}:{s['step_id']}"
		taken.add(node_id)
		ids[s["step_id"]] = node_id
	return ids


def _node(step: dict, node_id: str, gaps: int) -> dict:
	return {
		"id": node_id,
		"label": "New" if step["step_id"] == START_ID else step["name"],
		"lane": step["lane"],
		"lane_source": "design",
		"roles": [],
		"markers": None,
		"workflow": None,
		"missing": False,
		"step": step["step_id"],
		"intel_state": "Gap" if gaps else step["intel_state"],
		"gap_count": gaps,
		**({"subtype": step["subtype"]} if step.get("subtype") else {}),
		**design_api._status(step.get("doctype"), step.get("subtype")),
	}


def _edge(index: int, c: dict, node_ids: dict, names: dict) -> dict:
	variant = names.get(c["variant"]) if c["variant"] else None
	return {
		"id": f"e{index}",
		"from": node_ids[c["from"]],
		"to": node_ids[c["to"]],
		"kind": c["kind"] or "Manual",
		"variants": [variant] if variant else [],
		"in_variant": True,
		"requires_submitted": False,
		"partial_allowed": False,
		"gate": None,
		"blocked": False,
		"loop": None,
		"method": None,
		"source": "manual",
		"intel_state": c["intel_state"],
		"variant": variant,
		"override": False,
		"label": c["label"],
	}
