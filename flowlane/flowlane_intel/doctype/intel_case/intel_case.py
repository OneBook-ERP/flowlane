import frappe
from frappe.model.document import Document

from flowlane.intel.govern.keys import fingerprint


class IntelCase(Document):
	def validate(self):
		self.fingerprint = fingerprint(self.cycle, self.anchor_doctype, self.anchor_name)


def on_doctype_update():
	frappe.db.add_index("Intel Case", ["anchor_doctype", "anchor_name"], "intel_case_anchor_idx")
