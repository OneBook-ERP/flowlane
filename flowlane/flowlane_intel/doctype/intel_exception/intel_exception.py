import frappe
from frappe.model.document import Document

from flowlane.intel.govern.keys import fingerprint


class IntelException(Document):
	def validate(self):
		# One exception per document + type + detail, whatever case it is seen from. Re-runs upsert on this key; status / justification are never part of it.
		self.fingerprint = fingerprint(self.exception_type, self.ref_doctype, self.ref_name, self.transition or self.expected)


def on_doctype_update():
	frappe.db.add_index("Intel Exception", ["pack", "status"], "intel_exc_pack_status_idx")
