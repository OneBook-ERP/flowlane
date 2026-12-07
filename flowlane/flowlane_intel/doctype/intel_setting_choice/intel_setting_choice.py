# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelSettingChoice(Document):
	"""A design's choice for one setting of the inventory; rules in flowlane.intel.catalog.settings."""

	def validate(self):
		from flowlane.intel.catalog.settings import validate_choice

		validate_choice(self)
