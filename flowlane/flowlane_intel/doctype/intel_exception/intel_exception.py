import frappe
from frappe.model.document import Document

from flowlane.intel.govern.keys import fingerprint


def exception_fingerprint(exception_type, ref_doctype, ref_name, detail, cycle) -> str:
	"""One exception per document + type + detail + cycle: a document shared by two cycles gets one row each."""
	return fingerprint(exception_type, ref_doctype, ref_name, detail, cycle)


class IntelException(Document):
	def validate(self):
		# Re-runs upsert on this key; status / justification are never part of it.
		if self.case and not self.cycle:
			self.cycle = frappe.db.get_value("Intel Case", self.case, "cycle")
		self.fingerprint = exception_fingerprint(self.exception_type, self.ref_doctype, self.ref_name, self.transition or self.expected, self.cycle)


def on_doctype_update():
	frappe.db.add_index("Intel Exception", ["pack", "status"], "intel_exc_pack_status_idx")
