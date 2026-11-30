"""Frappe CRM document builders for the Lead management (LEAD) and Deal pipeline (DEAL) demo chains.

A CRM Lead / Deal is inserted in its entry status through CRM itself, then its status change log is replaced by the
planted, back-dated walk and its status set directly (CRM writes the log in `validate` with the wall clock, so a
generated history cannot go through it). A conversion mirrors `crm_lead.convert_to_deal`: the deal carries `lead`, and the
lead is set to Qualified without a log row (CRM's `mark_converted` uses db_set). Nothing here commits.
"""

import frappe
from frappe.utils import add_days, getdate

from flowlane.intel.demo.chains import ensure_customer, ensure_item, warehouse_for

LOG = "CRM Status Change Log"
CUSTOMER = "Demo CRM Customer"
ITEM = "Demo Widget Alpha"
DEMO_FIRST = "Intel Demo"  # first_name of every generated lead and deal; last_name is the company abbr (reset key)
OWNER_FIELDS = {"CRM Lead": "lead_owner", "CRM Deal": "deal_owner"}


def ensure_crm_masters() -> dict:
	"""The ERPNext integration's Data field Quotation.crm_deal (created as CRM does when the integration is enabled)."""
	if not frappe.get_meta("Quotation").has_field("crm_deal"):
		frappe.get_single("ERPNext CRM Settings").create_custom_fields_in_frappe_crm()
		frappe.clear_cache(doctype="Quotation")
	ensure_item(ITEM)
	return {"customer": ensure_customer(CUSTOMER), "item": ITEM}


def make_lead(abbr: str, seq: int, owner: str, walk: list, current: str | None = None, lost_reason: str | None = None) -> str:
	"""`walk` = [(status, ts, user)] from creation on; `current` overrides the final status (an unlogged move)."""
	doc = _insert("CRM Lead", walk, owner, {"first_name": DEMO_FIRST, "last_name": abbr, "organization": f"Intel Demo Org {abbr}-{seq:03d}"})
	_write_walk("CRM Lead", doc, walk, owner, current, lost_reason)
	return doc


def make_deal(abbr: str, owner: str, walk: list, lead: str | None = None, lost_reason: str | None = None) -> str:
	doc = _insert("CRM Deal", walk, owner, {"first_name": DEMO_FIRST, "last_name": abbr, "lead": lead})
	_write_walk("CRM Deal", doc, walk, owner, None, lost_reason)
	return doc


def mark_converted(lead: str, ts) -> None:
	"""CRM's mark_converted: Qualified (when it exists) and converted, by db_set, no log row."""
	frappe.db.set_value("CRM Lead", lead, {"status": "Qualified", "converted": 1, "modified": ts}, update_modified=False)


def make_quotation(company: str, deal: str, day, owner: str) -> str:
	"""A submitted quotation for the deal's customer, tagged with `crm_deal` as the integration's Create Quotation does."""
	day = getdate(day)
	doc = frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": CUSTOMER,
			"company": company,
			"crm_deal": deal,
			"transaction_date": day,
			"valid_till": add_days(getdate(), 30),
			"items": [{"item_code": ITEM, "qty": 5, "rate": 2400, "warehouse": warehouse_for(company)}],
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


def demo_names(doctype: str, abbr: str) -> list[str]:
	return frappe.get_all(doctype, filters={"first_name": DEMO_FIRST, "last_name": abbr}, pluck="name", order_by="creation desc")


def demo_quotations(company: str) -> list[str]:
	if not frappe.get_meta("Quotation").has_field("crm_deal"):
		return []
	return frappe.get_all("Quotation", filters={"company": company, "crm_deal": ["is", "set"], "party_name": CUSTOMER}, pluck="name")


# ---------------------------------------------------------------- internals


def _insert(doctype: str, walk: list, owner: str, values: dict) -> str:
	doc = frappe.get_doc({"doctype": doctype, "status": walk[0][0], OWNER_FIELDS[doctype]: owner, **values})
	doc.flags.ignore_permissions = True
	doc.insert()
	return doc.name


def _write_walk(doctype: str, name: str, walk: list, owner: str, current: str | None, lost_reason: str | None) -> None:
	frappe.db.delete(LOG, {"parent": name, "parenttype": doctype})
	for i, (status, ts, _user) in enumerate(walk):
		nxt = walk[i + 1] if i + 1 < len(walk) else (None, None, None)
		row = frappe.get_doc(
			{
				"doctype": LOG,
				"parent": name,
				"parenttype": doctype,
				"parentfield": "status_change_log",
				"idx": i + 1,
				"from": status,
				"from_date": ts,
				"to": nxt[0],
				"to_date": nxt[1],
				"log_owner": nxt[2] or owner,
				"duration": (nxt[1] - ts).total_seconds() if nxt[1] else None,
			}
		)
		row.name = frappe.generate_hash(length=10)
		row.db_insert()
	values = {"status": current or walk[-1][0], "creation": walk[0][1], "modified": walk[-1][1], "owner": owner, "modified_by": walk[-1][2] or owner}
	if lost_reason:
		values["lost_reason"] = lost_reason
	frappe.db.set_value(doctype, name, values, update_modified=False)
