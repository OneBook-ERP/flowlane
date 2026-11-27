"""Flowlane Client -> Process -> Sub Process chain that holds generated To-Be maps."""

import frappe
from frappe.utils.synchronization import filelock

DESIGN_SUB_PROCESS = "To-Be Design"
FALLBACK_CLIENT = "Process Intel"


def ensure_design_parent(cycle: str) -> str:
	with filelock(f"intel_parent_{frappe.scrub(cycle)}", timeout=30):
		return _ensure_chain(cycle)


def _ensure_chain(cycle: str) -> str:
	client = _ensure("Flowlane Client", {"client_name": _client_name()})
	title = frappe.db.get_value("Intel Cycle", cycle, "title") or cycle
	process = _ensure("Flowlane Process", {"client": client, "process_name": title})
	return _ensure("Flowlane Sub Process", {"parent_process": process, "title": DESIGN_SUB_PROCESS})


def _client_name() -> str:
	return frappe.defaults.get_global_default("company") or FALLBACK_CLIENT


def _ensure(doctype: str, values: dict) -> str:
	name = frappe.db.get_value(doctype, values)
	if name:
		return name
	return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True).name
