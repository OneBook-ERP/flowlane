# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelAcceptanceTest(Document):
	"""A Given/When/Then acceptance test of a design (standard §6): standard (from the library), requirement, gap or
	negative. Rules in flowlane.intel.acceptance.tests."""

	def validate(self):
		from flowlane.intel.acceptance.tests import validate_test

		validate_test(self)

	def on_trash(self):
		from flowlane.intel.acceptance.tests import trash_test

		trash_test(self)
