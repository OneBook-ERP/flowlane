"""Whitelisted endpoints behind the Signed Process Pack review page."""

import json
import re

import frappe
from frappe.utils.file_manager import save_file

from flowlane.intel.api.design import READ_ROLES
from flowlane.intel.design.generate import NEW, START_ID
from flowlane.intel.signoff import pack as pack_module
from flowlane.intel.signoff.pdf import render_pack_pdf
from flowlane.intel.signoff.snapshot import build_snapshot, lane_hashes

PACK = pack_module.PACK
LIST_FIELDS = ["name", "process_map", "cycle", "company", "version", "status", "content_hash", "effective_from", "submitted_by", "submitted_on"]
OPEN_STATES = ("Pending",)


def _can_read() -> None:
	frappe.only_for(READ_ROLES + ("Lane Manager",))


@frappe.whitelist()
def list_packs(map: str | None = None) -> list[dict]:
	_can_read()
	filters = {"process_map": map} if map else {}
	return frappe.get_all(PACK, filters=filters, fields=LIST_FIELDS, order_by="creation desc")


@frappe.whitelist()
def get_pack(pack: str) -> dict:
	_can_read()
	doc = frappe.get_doc(PACK, pack)
	snap = json.loads(doc.snapshot)
	return {
		"pack": {f: doc.get(f) for f in LIST_FIELDS + ["previous_pack", "pdf"]},
		"snapshot": snap,
		"graph": snapshot_graph(snap),
		"signatories": [_signatory(r) for r in doc.signatories],
		"my_scopes": _my_scopes(doc),
		"can_withdraw": doc.status == "In Review" and bool(set(frappe.get_roles()) & set(pack_module.CONSULTANT_ROLES)),
		"diff": json.loads(doc.change_summary) if doc.change_summary else None,
		"versions": frappe.get_all(
			PACK,
			filters={"cycle": doc.cycle, "company": doc.company},
			fields=["name", "version", "status"],
			order_by="creation desc",
		),
	}


def _signatory(row) -> dict:
	keys = ("scope", "user", "full_name", "designation", "status", "acted_on", "comment", "carried_from")
	return {k: row.get(k) for k in keys}


def _my_scopes(doc) -> list[str]:
	if doc.status != "In Review":
		return []
	return [r.scope for r in doc.signatories if r.user == frappe.session.user and r.status in OPEN_STATES]


@frappe.whitelist()
def prepare_submit(map: str) -> dict:
	"""What the submit dialog needs: scopes to sign, defaults from the previous version, eligible approvers."""
	frappe.only_for(pack_module.CONSULTANT_ROLES)
	snap = build_snapshot(map)
	scopes = list(lane_hashes(snap))
	previous = frappe.db.get_value(PACK, {"process_map": map, "status": ["in", ["Signed", "In Review", "Superseded"]]}, "name", order_by="creation desc")
	defaults = {}
	if previous:
		rows = frappe.get_all("Intel Signatory", filters={"parent": previous, "parenttype": PACK}, fields=["scope", "user", "designation"])
		defaults = {r.scope: {"user": r.user, "designation": r.designation} for r in rows}
	return {
		"scopes": scopes,
		"defaults": defaults,
		"approvers": _approvers(),
		"in_review": frappe.db.get_value(PACK, {"process_map": map, "status": "In Review"}, "name"),
		"empty": not snap["steps"],
	}


def _approvers() -> list[dict]:
	users = frappe.get_all("Has Role", filters={"role": pack_module.APPROVER_ROLE, "parenttype": "User"}, pluck="parent")
	return frappe.get_all(
		"User",
		filters={"name": ["in", [*users, "Administrator"]], "enabled": 1, "user_type": "System User"},
		fields=["name", "full_name"],
		order_by="full_name asc",
	)


@frappe.whitelist()
def submit_for_review(map: str, signatories, diagram_svg: str = "") -> str:
	if isinstance(signatories, str):
		signatories = json.loads(signatories)
	return pack_module.submit_for_review(map, signatories, _clean_svg(diagram_svg))


# The diagram field skips Frappe's HTML filter (it would strip every drawing attribute), so it is cleaned here.
_BAD_SVG = re.compile(
	r"<(script|foreignObject|iframe|object|embed|use)\b.*?(</\1\s*>|/>)|<(script|foreignObject|iframe|object|embed|use)\b[^>]*>|\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')|javascript:",
	re.I | re.S,
)


def _clean_svg(svg: str) -> str:
	svg = (svg or "").strip()
	if svg and not svg.lower().startswith("<svg"):
		frappe.throw(frappe._("The diagram must be an SVG"))
	return _BAD_SVG.sub("", svg)


@frappe.whitelist()
def act(pack: str, scope: str, decision: str, comment: str = "") -> dict:
	_can_read()
	return pack_module.act(pack, scope, decision, comment)


@frappe.whitelist()
def withdraw(pack: str) -> None:
	pack_module.withdraw(pack)


@frappe.whitelist()
def download_pdf(pack: str) -> str:
	_can_read()
	frappe.get_doc(PACK, pack).check_permission("read")
	doc = frappe.get_doc(PACK, pack)
	file = save_file(f"signed-pack-{doc.cycle}-v{doc.version}.pdf", render_pack_pdf(pack), PACK, pack, is_private=1)
	frappe.db.set_value(PACK, pack, "pdf", file.file_url, update_modified=False)
	return file.file_url


# ---------------------------------------------------------------- snapshot to diagram graph


def snapshot_graph(snap: dict) -> dict:
	"""A graph shaped like get_design's, built from the frozen snapshot, so the page reuses CycleDiagram."""
	node_ids = _node_ids(snap["steps"])
	gap_count = {}
	for gap in snap["gaps"]:
		gap_count[gap["step_id"]] = gap_count.get(gap["step_id"], 0) + 1
	nodes = [_node(s, node_ids[s["step_id"]], gap_count.get(s["step_id"], 0)) for s in snap["steps"]]
	names = _variant_names(snap["cycle"])
	edges = [_edge(i, c, node_ids, names) for i, c in enumerate(snap["connections"]) if c["from"] in node_ids and c["to"] in node_ids]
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
			node_id = s["doctype"]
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
