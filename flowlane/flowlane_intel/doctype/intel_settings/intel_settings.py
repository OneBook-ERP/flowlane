# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelSettings(Document):
	def validate(self):
		from flowlane.intel.register.ids import validate_settings

		validate_settings(self)
