import frappe
from frappe.model.document import Document

from flowlane.intel.govern.keys import fingerprint


class IntelEvent(Document):
	def validate(self):
		# Dedupe key for backfill / import: same document, event, instant and source is one event.
		self.fingerprint = fingerprint(self.ref_doctype, self.ref_name, self.event, self.ts, self.source)


def on_doctype_update():
	frappe.db.add_index("Intel Event", ["ref_doctype", "ref_name"], "intel_event_ref_idx")
	frappe.db.add_index("Intel Event", ["ts"], "intel_event_ts_idx")
