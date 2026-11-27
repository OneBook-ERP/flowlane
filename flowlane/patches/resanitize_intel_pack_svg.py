"""Rebuild every stored pack diagram through the allowlist sanitiser (the old regex cleaner could be bypassed).

diagram_svg is not part of any hash, so signatures stay valid. Written with db.set_value to skip the
frozen-field check: the drawing is the same, only unsafe markup goes.
"""

import frappe

from flowlane.intel.signoff.svg import sanitize_svg

PACK = "Intel Signed Pack"


def execute():
	for name, svg in frappe.get_all(PACK, filters={"diagram_svg": ["is", "set"]}, fields=["name", "diagram_svg"], as_list=True):
		frappe.db.set_value(PACK, name, "diagram_svg", _clean(svg), update_modified=False)


def _clean(svg: str) -> str:
	try:
		return sanitize_svg(svg)
	except frappe.ValidationError:
		return ""  # unparseable markup has no safe rendering; the pack shows "no diagram"
