import csv
import io

import frappe
from frappe.utils import get_datetime


def import_csv(source: str, file_url: str) -> dict:
	src = frappe.get_doc("Intel Import Source", source)
	cmap = frappe.parse_json(src.column_map) or {}
	content = frappe.get_doc("File", {"file_url": file_url}).get_content()
	if isinstance(content, bytes):
		content = content.decode("utf-8-sig")

	imported, unmatched = 0, []
	for row in csv.DictReader(io.StringIO(content)):
		try:
			if _import_row(src, cmap, row):
				imported += 1
		except _Unmatched as e:
			unmatched.append({**row, "reason": str(e)})
		except Exception as e:
			unmatched.append({**row, "reason": f"error: {e}"})

	src.db_set({"last_import": frappe.utils.now_datetime(), "imported_count": imported, "unmatched_count": len(unmatched)})
	return {"imported": imported, "unmatched": unmatched}


class _Unmatched(Exception):
	pass


def _import_row(src, cmap, row) -> bool:
	"""True if a new event was written, False if it was a duplicate."""
	ref = (row.get(cmap.get("ref")) or "").strip()
	if not ref:
		raise _Unmatched("blank reference")
	hits = frappe.get_all(src.target_doctype, filters={src.match_field: ref}, pluck="name", limit=2)
	if not hits:
		raise _Unmatched("no matching document")
	if len(hits) > 1:
		raise _Unmatched("ambiguous match")
	name = hits[0]
	ts_raw = (row.get(cmap.get("ts")) or "").strip()
	if not ts_raw:
		raise _Unmatched("blank timestamp")
	try:
		ts = get_datetime(ts_raw)
	except Exception:
		raise _Unmatched("bad timestamp") from None
	who = row.get(cmap.get("user_or_lane")) or None
	is_user = bool(who) and frappe.db.exists("User", who)
	has_company = frappe.get_meta(src.target_doctype).has_field("company")
	event = frappe.get_doc(
		{
			"doctype": "Intel Event",
			"ref_doctype": src.target_doctype,
			"ref_name": name,
			"company": frappe.db.get_value(src.target_doctype, name, "company") if has_company else None,
			"event": "Imported",
			"ts": ts,
			"user": who if is_user else None,
			"lane": None if is_user else who,
			"ts_quality": "Approx",
			"source": "Import",
			"note": row.get(cmap.get("note")) or None,
		}
	)
	try:
		event.insert(ignore_permissions=True)  # the endpoint is role-gated; Intel Consultant has read only on events
	except frappe.UniqueValidationError:
		return False
	return True
