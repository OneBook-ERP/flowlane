# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelMigrationEntity(Document):
	"""A data migration entity of a design (standard §3 section 11); rules in flowlane.intel.register.inventories."""

	def validate(self):
		from flowlane.intel.register import inventories

		inventories.validate_migration(self)
