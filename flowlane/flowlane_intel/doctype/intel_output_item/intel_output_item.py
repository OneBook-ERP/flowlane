# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelOutputItem(Document):
	"""A report, print, notification or dashboard of a design (standard §3 section 9); rules in flowlane.intel.register.inventories."""

	def validate(self):
		from flowlane.intel.register import inventories

		inventories.validate_output(self)
