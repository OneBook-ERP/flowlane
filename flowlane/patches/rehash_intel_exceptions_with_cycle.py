"""Add the cycle to the fingerprint of existing Intel Exceptions (taken from their case); status and justification are untouched."""

import frappe

from flowlane.flowlane_intel.doctype.intel_exception.intel_exception import exception_fingerprint

EXC = "Intel Exception"


def execute():
	for row in frappe.get_all(EXC, fields=["name", "exception_type", "ref_doctype", "ref_name", "transition", "expected", "case", "cycle"], limit_page_length=0):
		cycle = row.cycle or (frappe.db.get_value("Intel Case", row.case, "cycle") if row.case else None)
		fp = exception_fingerprint(row.exception_type, row.ref_doctype, row.ref_name, row.transition or row.expected, cycle)
		frappe.db.set_value(EXC, row.name, {"cycle": cycle, "fingerprint": fp}, update_modified=False)
