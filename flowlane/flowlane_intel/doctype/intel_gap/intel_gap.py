# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


class IntelGap(Document):
	def validate(self):
		if not (self.acceptance_test or "").strip():
			frappe.throw(frappe._("Acceptance test is required"))
		if self.status == "Verified":
			self.verified_by = self.verified_by or frappe.session.user
			self.verified_on = self.verified_on or now_datetime()
