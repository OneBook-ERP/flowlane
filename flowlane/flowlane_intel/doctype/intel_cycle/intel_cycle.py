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
		for doctype, field in fields.items():
			self._check_field_exists(doctype, field)
			self._check_other_cycles(doctype, field)

	def _check_field_exists(self, doctype: str, field: str):
		# a DocType missing on this site is reported (and left out) by the cycle graph, not here
		if frappe.db.exists("DocType", doctype) and not frappe.get_meta(doctype).has_field(field):
			frappe.throw(_("{0} has no field {1} to use as discriminator").format(doctype, field))

	def _check_other_cycles(self, doctype: str, field: str):
		"""Doc Links store one sub-type per DocType, so every cycle must narrow a DocType by the same field."""
		other = frappe.get_all(
			"Intel Cycle Member",
			filters={
				"parenttype": "Intel Cycle",
				"parent": ["!=", self.name or ""],
				"member_doctype": doctype,
				"discriminator_field": ["not in", ["", field]],
			},
			fields=["parent", "discriminator_field"],
			limit=1,
		)
		if other:
			frappe.throw(
				_("{0} is narrowed by {1} in cycle {2}; use the same discriminator, not {3}").format(
					doctype, other[0].discriminator_field, other[0].parent, field
				)
			)
