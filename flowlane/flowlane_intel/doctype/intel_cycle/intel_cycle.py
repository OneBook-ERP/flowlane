# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class IntelCycle(Document):
	def validate(self):
		self.validate_discriminators()

	def validate_discriminators(self):
		"""Rows of one member DocType share one discriminator field; values need a field."""
		fields: dict = {}
		for row in self.members:
			values = (row.discriminator_values or "").strip()
			if values and not row.discriminator_field:
				frappe.throw(_("Row {0}: sub-type values need a Discriminator Field").format(row.idx))
			if not row.discriminator_field:
				continue
			first = fields.setdefault(row.member_doctype, row.discriminator_field)
			if first != row.discriminator_field:
				frappe.throw(
					_("Row {0}: {1} already uses discriminator {2}, not {3}").format(
						row.idx, row.member_doctype, first, row.discriminator_field
					)
				)
