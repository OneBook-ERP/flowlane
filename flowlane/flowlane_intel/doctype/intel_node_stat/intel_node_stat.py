import frappe
from frappe.model.document import Document


class IntelNodeStat(Document):
	pass


def on_doctype_update():
	frappe.db.add_index("Intel Node Stat", ["pack", "period"], "intel_node_pack_period_idx")
