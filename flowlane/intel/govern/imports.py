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
		name = frappe.db.get_value(src.target_doctype, {src.match_field: row.get(cmap.get("ref"))}, "name")
		if not name:
			unmatched.append(row)
			continue
		who = row.get(cmap.get("user_or_lane")) or None
		is_user = bool(who) and frappe.db.exists("User", who)
		event = frappe.get_doc(
			{
				"doctype": "Intel Event",
				"ref_doctype": src.target_doctype,
				"ref_name": name,
				"company": frappe.db.get_value(src.target_doctype, name, "company")
				if frappe.get_meta(src.target_doctype).has_field("company")
				else None,
				"event": "Imported",
				"ts": get_datetime(row.get(cmap.get("ts"))),
				"user": who if is_user else None,
				"lane": None if is_user else who,
				"ts_quality": "Approx",
				"source": "Import",
				"note": row.get(cmap.get("note")) or None,
			}
		)
		try:
			event.insert()
			imported += 1
		except frappe.UniqueValidationError:
			pass  # re-import of the same row

	src.db_set({"last_import": frappe.utils.now_datetime(), "imported_count": imported, "unmatched_count": len(unmatched)})
	return {"imported": imported, "unmatched": unmatched}
