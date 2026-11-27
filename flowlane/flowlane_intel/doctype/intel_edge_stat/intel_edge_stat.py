import frappe
from frappe.model.document import Document


class IntelEdgeStat(Document):
	pass


def on_doctype_update():
	frappe.db.add_index("Intel Edge Stat", ["pack", "period"], "intel_edge_pack_period_idx")
