import frappe
from frappe.model.document import Document


class IntelImportSource(Document):
	def validate(self):
		if self.target_doctype and self.match_field:
			valid = {"name"} | {f.fieldname for f in frappe.get_meta(self.target_doctype).fields}
			if self.match_field not in valid:
				frappe.throw(f"Match field {self.match_field} does not exist on {self.target_doctype}")
