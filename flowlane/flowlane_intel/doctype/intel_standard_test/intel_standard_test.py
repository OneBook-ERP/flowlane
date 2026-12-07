# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class IntelStandardTest(Document):
	"""A test of the OneBook standard test library (`STD-<CYCLE>-T-<nn>`), reusable across clients. Rules in
	flowlane.intel.acceptance.library."""

	def autoname(self):
		from flowlane.intel.acceptance.library import next_std_id

		self.std_id = next_std_id(self.cycle)  # never supplied by a caller: IDs come from the series only
		self.name = self.std_id

	def validate(self):
		from flowlane.intel.acceptance.library import validate_standard_test

		validate_standard_test(self)

	def on_trash(self):
		if not frappe.flags.get("intel_register_purge"):
			frappe.throw(frappe._("A standard test is never deleted: retire it instead"))
