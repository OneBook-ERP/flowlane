"""Audit pack: how the organisation ran against the signed process, as PDF or CSV.

One section per pack version that measured cases in the period. PDF text goes through an autoescaped Jinja template
(user input never becomes markup); CSV cells that a spreadsheet could read as a formula get a leading apostrophe.
"""

import csv
import io
from pathlib import Path

import frappe
from frappe.utils import format_datetime, now_datetime
from frappe.utils.file_manager import save_file
from frappe.utils.pdf import get_pdf
from jinja2 import Environment

from flowlane.intel.govern import report

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "intel_audit.html"
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
ROW_LIMIT = 5000
COLUMNS = ("Pack version", "Type", "Status", "Transition", "Reference", "User", "Lane", "When", "Expected", "Actual", "Justification", "Reviewed by")


def safe_cell(value) -> str:
	text = "" if value is None else str(value)
	return "'" + text if text.startswith(FORMULA_START) else text


def render_audit(pack: str, p_from, p_to, fmt: str) -> tuple[bytes, str]:
	if fmt not in ("pdf", "csv"):
		frappe.throw(frappe._("Unknown format"))
	doc = frappe.get_doc(report.PACK, pack)
	data = audit_data(doc, p_from, p_to)
	name = f"audit-{doc.cycle}-{doc.company}".replace(" ", "-").lower()
	if fmt == "csv":
		return _csv(data), f"{name}.csv"
	return _pdf(data), f"{name}.pdf"


def export_audit(pack: str, period_from, period_to, fmt: str) -> str:
	"""Renders the audit pack into a private File attached to the pack and returns its file_url."""
	content, filename = render_audit(pack, period_from, period_to, fmt)
	return save_file(filename, content, report.PACK, pack, is_private=1).file_url


def audit_data(doc, p_from, p_to) -> dict:
	return {
		"cycle": doc.cycle,
		"company": doc.company,
		"period_from": str(p_from or ""),
		"period_to": str(p_to or ""),
		"generated": format_datetime(now_datetime(), "dd MMM yyyy HH:mm"),
		"quality": data_quality(doc, p_from, p_to),
		"sections": [_section(p, p_from, p_to) for p in _packs_in_period(doc, p_from, p_to)],
	}


def _packs_in_period(doc, p_from, p_to) -> list:
	"""Pack versions that measured cases in the period; the requested pack is always present."""
	out = []
	for version in report.pack_versions(doc):
		pack = frappe.get_doc(report.PACK, version.name)
		if pack.name == doc.name or report.headline(pack, p_from, p_to)["measured"]:
			out.append(pack)
	return out or [doc]


def _section(pack, p_from, p_to) -> dict:
	rows, total = report.exception_rows(pack.name, p_from=p_from, p_to=p_to, limit=ROW_LIMIT)
	note = _open_note(pack.name, p_from, p_to)
	if total > ROW_LIMIT:
		note += f". Only the first {ROW_LIMIT} of {total} exceptions are listed"
	return {
		"version": pack.version,
		"status": pack.status,
		"hash": pack.content_hash,
		"effective": format_datetime(pack.effective_from, "dd MMM yyyy") if pack.effective_from else "",
		"headline": report.headline(pack, p_from, p_to),
		"exceptions": [_row(r) for r in rows],
		"open_note": note,
		"truncated": total > ROW_LIMIT,
	}


def _open_note(pack: str, p_from, p_to) -> str:
	by_status = {s: report.count_exceptions(pack, s, p_from, p_to) for s in ("Unreviewed", "Justified", "Rejected", "Accepted into design")}
	return ", ".join(f"{n} {s.lower()}" for s, n in by_status.items() if n) or "no exceptions"


def _row(r) -> dict:
	row = {f: ("" if r.get(f) is None else r.get(f)) for f in report.EXC_FIELDS}
	row["ts"] = format_datetime(r.ts, "dd MMM yyyy HH:mm") if r.ts else ""
	return row


def data_quality(doc, p_from, p_to) -> dict:
	"""Event provenance of the company's cycle documents in the period: exact vs approximate timestamps, manual, imported."""
	members = frappe.get_all("Intel Cycle Member", filters={"parent": doc.cycle}, pluck="member_doctype")
	E = frappe.qb.DocType("Intel Event")
	q = frappe.qb.from_(E).where(E.company == doc.company).where(E.ref_doctype.isin(members or [""]))
	q = report._period(q, E, E.ts, p_from, p_to)
	by = {}
	for column in (E.ts_quality, E.source):
		for key, n in q.select(column, report.Count("*")).groupby(column).run():
			by[key] = n
	total = sum(by.get(k, 0) for k in ("Exact", "Approx"))
	return {"events": total, "exact": by.get("Exact", 0), "approx": by.get("Approx", 0), "manual": by.get("Manual", 0), "imported": by.get("Import", 0)}


def _pdf(data: dict) -> bytes:
	# autoescape: justifications and document names are user input and must not run in the PDF renderer
	html = Environment(autoescape=True).from_string(TEMPLATE.read_text()).render(data)
	options = {"footer-center": f"{data['cycle']} · {data['company']} · page [page] of [topage]", "footer-font-size": "8", "page-size": "A4", "margin-top": "14mm", "margin-bottom": "16mm", "margin-left": "12mm", "margin-right": "12mm"}
	return get_pdf(html, options)


def _csv(data: dict) -> bytes:
	out = io.StringIO()
	writer = csv.writer(out)
	writer.writerow(COLUMNS)
	for section in data["sections"]:
		for e in section["exceptions"]:
			cells = (section["version"], e["exception_type"], e["status"], e["transition"], f"{e['ref_doctype']} {e['ref_name']}", e["user"], e["lane"], e["ts"], e["expected"], e["actual"], e["justification"], e["reviewed_by"])
			writer.writerow([safe_cell(c) for c in cells])
		if section["truncated"]:
			writer.writerow([section["version"], "NOTE", "", f"Truncated: {section['open_note']}"])
	return out.getvalue().encode("utf-8-sig")
