import frappe
from frappe.model.document import Document

from flowlane.intel.signoff.svg import sanitize_svg

FROZEN_STATUSES = ("In Review", "Signed", "Superseded")
FROZEN_FIELDS = ("process_map", "cycle", "company", "version", "snapshot", "content_hash", "lane_hashes", "previous_pack", "change_summary", "diagram_svg", "stage", "base_pack", "app_versions")
FLAG = "intel_pack_write"


class IntelSignedPack(Document):
	def validate(self):
		"""An In Review / Signed / Superseded pack's content is immutable; workflow code opts in via the flag."""
		# The field skips Frappe's XSS filter, so every write path (API, Desk, REST) is rebuilt here.
		self.diagram_svg = sanitize_svg(self.diagram_svg)
		if self.is_new() or frappe.flags.get(FLAG):
			return
		before = self.get_doc_before_save()
		if before and before.status in FROZEN_STATUSES:
			for field in FROZEN_FIELDS:
				if self.get(field) != before.get(field):
					frappe.throw(frappe._("A pack under review or signed cannot be edited"))
		if before and before.status in ("Signed", "Superseded") and _rows(self) != _rows(before):
			frappe.throw(frappe._("Signatories of a signed pack cannot be changed"))

	def on_trash(self):
		if self.status in FROZEN_STATUSES and not frappe.flags.get(FLAG):
			frappe.throw(frappe._("A pack under review or signed cannot be deleted"))


def _rows(doc) -> list:
	return [r.as_dict(no_nulls=False, no_default_fields=True) for r in doc.signatories]
