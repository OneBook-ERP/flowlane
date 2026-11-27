# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class IntelRoleMatrixRow(Document):
	def validate(self):
		duplicate = frappe.db.exists(
			"Intel Role Matrix Row",
			{
				"process_map": self.process_map,
				"lane": self.lane,
				"doctype_name": self.doctype_name,
				"action": self.action,
				"name": ("!=", self.name),
			},
		)
		if duplicate:
			frappe.throw(
				frappe._("A row for {0} / {1} / {2} already exists: {3}").format(
					self.lane, self.doctype_name, self.action, duplicate
				),
				frappe.DuplicateEntryError,
			)
