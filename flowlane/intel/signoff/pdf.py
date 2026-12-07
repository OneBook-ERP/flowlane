"""Signed Process Pack as a short PDF: HTML from a Jinja template, rendered by Frappe's PDF generator."""

import base64
import json
import re
from pathlib import Path

import frappe
from jinja2 import Environment
from frappe.utils import format_datetime
from frappe.utils.pdf import get_pdf

from flowlane.intel.signoff.snapshot import OVERALL
from flowlane.intel.signoff.svg import sanitize_svg

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "intel_pack.html"
PACK = "Intel Signed Pack"
SECTIONS = ("steps", "connections", "rules", "roles", "gaps", "scope", "context", "requirements", "gap_elements")
FLOW_KEYS = ("cycle", "company", "variants", "steps", "connections", "rules", "roles", "scope", "gates")


def render_pack_html(pack: str) -> str:
	doc = frappe.get_doc(PACK, pack)
	snap = _view(doc)
	change = json.loads(doc.change_summary or "{}")
	context = {
		"pack": doc,
		"short_hash": doc.content_hash[:12],
		"snap": snap,
		"stage": doc.get("stage") or "Full",
		"elements": _elements_by_req(snap),
		"step_name": {s["step_id"]: s["name"] for s in snap["steps"]},
		"signatories": [_signatory(r) for r in doc.signatories],
		"summary": _summary(snap),
		"integrations": [s for s in snap["steps"] if s["intel_state"] == "Manual" or not s["doctype"]],
		"scope_items": {k: [s["text"] for s in snap["scope"] if s["kind"] == k] for k in sorted({s["kind"] for s in snap["scope"]})},
		"change": change,
		"has_change": bool(doc.previous_pack) and any(change.get(k) for k in ("added", "removed", "changed")),
		"change_rows": _change_rows(change),
		"diagram_src": _diagram_src(doc.diagram_svg),
		"effective": format_datetime(doc.effective_from, "dd MMM yyyy") if doc.effective_from else "",
		"OVERALL": OVERALL,
	}
	# autoescape: rule and gap text is user input and must not run in the PDF renderer
	return Environment(autoescape=True).from_string(TEMPLATE.read_text()).render(context)


def _view(doc) -> dict:
	"""What the PDF shows: the pack's snapshot; a stage-B pack also the flow of the A it was signed on (read-only)."""
	snap = json.loads(doc.snapshot)
	base = {}
	if doc.get("stage") == "B" and doc.get("base_pack"):
		base = json.loads(frappe.db.get_value(PACK, doc.base_pack, "snapshot") or "{}")
	view = {k: base.get(k, []) for k in FLOW_KEYS}
	view.update({"variants": base.get("variants", []), "scope": base.get("scope", []), "gaps": []})
	view.update(snap)
	return view


def _elements_by_req(snap: dict) -> dict:
	out = {}
	for e in snap.get("gap_elements", []):
		out.setdefault(e["req_id"], []).append(e)
	return out


_ROOT = re.compile(r"<svg\b[^>]*>", re.I)
_VIEWBOX = re.compile(r'viewBox="\s*[-\d.]+[ ,]+[-\d.]+[ ,]+([\d.]+)[ ,]+([\d.]+)\s*"')
_SIZE = re.compile(r'\s(width|height)="[^"]*"')
FIT_WIDTH = 680  # px; the printable A4 width in wkhtmltopdf's 96dpi layout


def _diagram_src(svg: str | None) -> str:
	"""The map goes in as an image: an SVG in image context cannot fetch subresources or run script."""
	svg = sanitize_svg(svg)
	if not svg:
		return ""
	return "data:image/svg+xml;base64," + base64.b64encode(_fit_svg(svg).encode()).decode()


def _fit_svg(svg: str) -> str:
	"""wkhtmltopdf's old WebKit ignores height:auto on inline SVG: give the root explicit pixel width and height."""
	root = _ROOT.search(svg)
	box = root and _VIEWBOX.search(root.group(0))
	if not box or float(box.group(1)) <= 0:
		return svg
	height = round(FIT_WIDTH * float(box.group(2)) / float(box.group(1)))
	tag = _SIZE.sub("", root.group(0))
	return svg.replace(root.group(0), tag[:-1] + f' width="{FIT_WIDTH}" height="{height}">', 1)


def _signatory(row) -> dict:
	status = "Approved" if row.status == "Carried" else row.status
	return {
		"scope": row.scope,
		"name": row.full_name or row.user,
		"designation": row.designation or "",
		"status": row.status,
		"label": status + (f" (carried from {row.carried_from})" if row.status == "Carried" else ""),
		"date": format_datetime(row.acted_on, "dd MMM yyyy") if row.acted_on else "",
	}


def _summary(snap: dict) -> str:
	if snap.get("stage") == "B":
		reqs = snap.get("requirements", [])
		return f"{len(reqs)} requirements + {len(snap.get('gap_elements', []))} gap elements on {snap['cycle']}"
	deviations = sum(1 for c in snap["connections"] if c["intel_state"] == "Deviation")
	n = lambda c, noun: f"{c} {noun}" if c == 1 else f"{c} {noun}s"  # noqa: E731
	return (
		f"Standard {snap['cycle']} + {n(deviations, 'deviation')} + {n(len(snap.get('gaps', [])), 'gap')} + "
		f"{n(len(snap['rules']), 'rule')} + {n(len(snap['roles']), 'role rule')}"
	)


def _change_rows(change: dict) -> list[dict]:
	rows = []
	for kind in ("added", "removed"):
		for section in SECTIONS:
			rows += [{"kind": kind, "section": section, "text": _describe(section, r)} for r in change.get(kind, {}).get(section, [])]
	for section in SECTIONS:
		rows += [{"kind": "changed", "section": section, "text": _describe(section, c["new"])} for c in change.get("changed", {}).get(section, [])]
	return rows


def _describe(section: str, row: dict) -> str:
	if section == "steps":
		return f"{row['name']} ({row['lane']})"
	if section == "connections":
		return f"{row['from']} to {row['to']}" + (f" [{row['variant']}]" if row.get("variant") else "")
	if section == "rules":
		return row.get("plain_text") or row.get("rule_type") or "rule"
	if section == "roles":
		return f"{row['lane']}: {row['action']} {row['doctype_name']}"
	if section == "gaps":
		return f"{row['title']} ({row['gap_type']})"
	if section == "requirements":
		return f"{row['req_id']}: {row['story']}"
	if section == "gap_elements":
		return f"{row['gap_id']}: {row['behaviour']} ({row.get('fix_type') or '?'})"
	if section == "context":
		return f"{row['kind']}: {row['text']}"
	return f"{row['kind']}: {row['text']}"


def render_pack_pdf(pack: str) -> bytes:
	doc = frappe.get_doc(PACK, pack)
	footer = f"{doc.cycle} v{doc.version} · hash {doc.content_hash[:12]} · page [page] of [topage]"
	options = {
		"footer-center": footer,
		"footer-font-size": "8",
		"margin-top": "14mm",
		"margin-bottom": "16mm",
		"margin-left": "14mm",
		"margin-right": "14mm",
		"page-size": "A4",
	}
	return get_pdf(render_pack_html(pack), options)


DOCUMENT_TEMPLATE = TEMPLATE.parent / "intel_document.html"


def render_document_html(map: str, pack: str | None = None) -> str:
	"""The client view (standard §3) as HTML: pinned to a stage-A pack, or the live draft (marked as such)."""
	from flowlane.intel.register.document import document_model

	return _document_html(document_model(map, "client", pack))


def _document_html(model: dict) -> str:
	return Environment(autoescape=True).from_string(DOCUMENT_TEMPLATE.read_text()).render(model)


def render_document_pdf(map: str, pack: str | None = None) -> bytes:
	from flowlane.intel.register.document import document_model

	model = document_model(map, "client", pack)
	label = f"{model['meta']['cycle']} · client view" + (" · DRAFT — not signed" if model["meta"]["draft"] else "")
	options = {
		"footer-center": f"{label} · page [page] of [topage]",
		"footer-font-size": "8",
		"margin-top": "14mm",
		"margin-bottom": "16mm",
		"margin-left": "14mm",
		"margin-right": "14mm",
		"page-size": "A4",
	}
	return get_pdf(_document_html(model), options)
