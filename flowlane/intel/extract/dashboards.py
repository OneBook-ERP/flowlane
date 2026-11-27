"""Read document-link relationships from DocType dashboard configuration."""

import frappe


def scan_dashboards(doctypes: list[str]) -> list[tuple[str, str, str]]:
	"""Return `(from, to, fieldname)` for links between the given doctypes.

	A dashboard on X listing Y means Y holds a link to X, so the edge is X -> Y.
	`internal_links` (X links to Z) gives Z -> X.
	"""
	wanted = set(doctypes)
	edges = []
	for dt in doctypes:
		try:
			data = frappe.get_meta(dt).get_dashboard_data() or {}
		except Exception:
			continue
		fieldname = data.get("fieldname") or ""
		special = data.get("non_standard_fieldnames") or {}
		for group in data.get("transactions") or []:
			for item in group.get("items") or []:
				if item in wanted:
					edges.append((dt, item, special.get(item, fieldname)))
		for source, path in (data.get("internal_links") or {}).items():
			if source in wanted:
				edges.append((source, dt, ".".join(path) if isinstance(path, (list, tuple)) else path))
	return edges
