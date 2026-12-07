# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntelSettingItem(Document):
	"""A setting of the OneBook settings inventory (standard §3 section 5): catalog content, seeded from
	flowlane/intel/catalog/seed/onebook/settings_<cycle>.json and never edited on a site."""
