import frappe


def assert_not_intel_map(map: str) -> None:
	"""Block classic-editor writes to maps owned by the Process Intel Designer."""
	if frappe.db.get_value("Flowlane Process Map", map, "intel_role"):
		frappe.throw(
			frappe._(
				"This map is managed by Process Intel — edit it in /flowlane/intel/design/{0}"
			).format(map),
			title=frappe._("Managed by Process Intel"),
		)
