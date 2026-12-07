# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


class IntelGap(Document):
	"""A gap element of the requirement register (`requirement` set, R69), or a row from before the register: such a row
	is `legacy` and its map_step / gap_type / title / acceptance_test are what schema-1/2 snapshots froze."""

	def validate(self):
		from flowlane.intel.register.requirement import guard_element, validate_element

		if not self.requirement:
			self.legacy = 1
		guard_element(self)
		if self.legacy and not (self.acceptance_test or "").strip():
			frappe.throw(frappe._("Acceptance test is required"))
		validate_element(self)
		if self.status == "Verified":
			self.verified_by = self.verified_by or frappe.session.user
			self.verified_on = self.verified_on or now_datetime()

	def on_trash(self):
		from flowlane.intel.register.requirement import trash_element

		trash_element(self)
