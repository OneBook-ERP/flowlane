# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class IntelSettingChoice(Document):
	"""A design's choice for one setting of the inventory; rules in flowlane.intel.catalog.settings."""

	def validate(self):
		from flowlane.intel.catalog.settings import validate_choice

		validate_choice(self)


def on_doctype_update():
	"""(company, settings_doctype, fieldname) index: the one-choice-per-field check locks it (R165). Not unique: rows
	made before choices were shared may still disagree until a consultant keeps one (R149)."""
	frappe.db.add_index("Intel Setting Choice", ["company", "settings_doctype", "fieldname"], index_name="company_field")
