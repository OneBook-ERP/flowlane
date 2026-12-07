# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelBuildArtefact(Document):
	"""A record, file or commit that builds a gap element (found by its G-ID tag, or linked by hand). Rules in
	flowlane.intel.acceptance.artefacts."""

	def validate(self):
		from flowlane.intel.acceptance.artefacts import validate_artefact

		validate_artefact(self)
