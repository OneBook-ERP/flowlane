# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelIntegration(Document):
	"""An integration of a design (standard §3 section 10), ID `<CLIENT>-<CYCLE>-I<nn>`; rules in flowlane.intel.register.inventories."""

	def autoname(self):
		from flowlane.intel.register import inventories

		inventories.name_integration(self)

	def validate(self):
		from flowlane.intel.register import inventories

		inventories.validate_integration(self)

	def on_trash(self):
		from flowlane.intel.register import inventories

		inventories.trash_integration(self)
