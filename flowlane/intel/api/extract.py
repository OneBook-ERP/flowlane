import frappe

ALLOWED_ROLES = {"System Manager", "Intel Consultant"}


@frappe.whitelist(methods=["POST"])
def rescan() -> str:
	if not ALLOWED_ROLES & set(frappe.get_roles()):
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
	job = frappe.enqueue(
		"flowlane.intel.extract.runner.run_extraction",
		queue="long",
		job_id="flowlane_intel_extract",
		deduplicate=True,
	)
	return getattr(job, "id", "") or ""


@frappe.whitelist()
def get_last_run() -> dict:
	if not ALLOWED_ROLES & set(frappe.get_roles()):
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
	rows = frappe.get_all(
		"Intel Extractor Run",
		fields=["name", "started_on", "finished_on", "status", "apps_scanned", "counts", "diff_summary", "error"],
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else {}
