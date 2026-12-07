# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class IntelRequirement(Document):
	def autoname(self):
		from flowlane.intel.register.requirement import name_requirement

		name_requirement(self)

	def validate(self):
		from flowlane.intel.register.requirement import validate_requirement

		validate_requirement(self)

	def on_trash(self):
		if not frappe.flags.get("intel_register_purge"):
			frappe.throw(frappe._("A requirement is never deleted: reject it instead"))
