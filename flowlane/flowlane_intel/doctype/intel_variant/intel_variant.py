import frappe
from frappe import _
from frappe.model.document import Document


class IntelVariant(Document):
	def validate(self):
		clash = frappe.db.exists(
			"Intel Variant",
			{"cycle": self.cycle, "variant_name": self.variant_name, "name": ("!=", self.name)},
		)
		if clash:
			frappe.throw(_("Variant {0} already exists in cycle {1}").format(self.variant_name, self.cycle))
