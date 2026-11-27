import frappe
from frappe.model.document import Document

from flowlane.intel.govern.keys import fingerprint


class IntelDocLink(Document):
	def validate(self):
		self.fingerprint = fingerprint(self.from_doctype, self.from_name, self.to_doctype, self.to_name)


def on_doctype_update():
	frappe.db.add_index("Intel Doc Link", ["from_doctype", "from_name"], "intel_link_from_idx")
	frappe.db.add_index("Intel Doc Link", ["to_doctype", "to_name"], "intel_link_to_idx")
