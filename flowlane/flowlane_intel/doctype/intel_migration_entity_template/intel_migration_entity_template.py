# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelMigrationEntityTemplate(Document):
	"""A data migration entity of the OneBook catalog (seed/onebook/migration_<cycle>.json)."""
