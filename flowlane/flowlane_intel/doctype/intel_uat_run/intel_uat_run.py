# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelUATRun(Document):
	"""A UAT run of a design: entry / exit criteria, one result per test, the business owner's signature. Rules in
	flowlane.intel.acceptance.uat."""

	def autoname(self):
		from flowlane.intel.acceptance.uat import name_run

		name_run(self)

	def validate(self):
		from flowlane.intel.acceptance.uat import validate_run

		validate_run(self)

	def on_trash(self):
		from flowlane.intel.acceptance.uat import trash_run

		trash_run(self)
