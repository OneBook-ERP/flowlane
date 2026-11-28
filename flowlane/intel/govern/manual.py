import frappe


def add_manual_event(ref_doctype, ref_name, note=None, ts=None, lane=None, channel=None) -> str:
	text = f"[{channel}] {note}" if channel and note else (note or channel)
	doc = frappe.get_doc(
		{
			"doctype": "Intel Event",
			"ref_doctype": ref_doctype,
			"ref_name": ref_name,
			"company": frappe.db.get_value(ref_doctype, ref_name, "company")
			if frappe.get_meta(ref_doctype).has_field("company")
			else None,
			"event": "Manual",
			"ts": ts or frappe.utils.now_datetime(),
			"user": frappe.session.user,
			"lane": lane,
			"ts_quality": "Approx",
			"source": "Manual",
			"note": text,
		}
	).insert(ignore_permissions=True)  # callers gate by role
	return doc.name
