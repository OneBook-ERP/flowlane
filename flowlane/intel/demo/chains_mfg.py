"""ERPNext document builders for the manufacturing and inventory demo chains. Nothing here commits.

Dates are back-dated through the documents' own date fields; Stock Entries get an explicit posting time so the
stock ledger order follows the planted order within a day.
"""

import frappe
from frappe.utils import add_days, getdate

from flowlane.intel.demo.chains import ensure_item, warehouse_for

RAW_ITEMS = {"Demo Plate Steel": 30, "Demo Wire Coil": 22, "Demo Bolt Pack": 8}
FINISHED = {  # item -> BOM quantities per unit
	"Demo Gearbox": {"Demo Plate Steel": 2, "Demo Wire Coil": 1, "Demo Bolt Pack": 4},
	"Demo Motor Housing": {"Demo Plate Steel": 3, "Demo Bolt Pack": 2},
}
INV_ITEMS = {"Demo Pallet Rack": 55, "Demo Storage Bin": 18, "Demo Shelf Unit": 90}
RAW_STOCK_QTY = 40000
INV_STOCK_QTY = 20000
BRANCH = "Demo Branch Store"


def ensure_item_masters() -> None:
	for code in (*RAW_ITEMS, *FINISHED, *INV_ITEMS):
		ensure_item(code)


def ensure_warehouse(company: str, name: str) -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Warehouse", full):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": name, "company": company, "parent_warehouse": f"All Warehouses - {abbr}"}).insert(ignore_permissions=True)
	return full


def wh(company: str, name: str) -> str:
	return f"{name} - {frappe.get_cached_value('Company', company, 'abbr')}"


def ensure_boms(company: str) -> dict:
	"""One submitted default BOM per finished item for the company; returns {item: bom name}."""
	out = {}
	for item, parts in FINISHED.items():
		bom = frappe.db.get_value("BOM", {"item": item, "company": company, "docstatus": 1, "is_default": 1}, "name")
		if not bom:
			doc = frappe.get_doc(
				{
					"doctype": "BOM",
					"item": item,
					"quantity": 1,
					"company": company,
					"is_active": 1,
					"is_default": 1,
					"with_operations": 0,
					"items": [{"item_code": code, "qty": qty, "rate": RAW_ITEMS[code]} for code, qty in parts.items()],
				}
			)
			doc.flags.ignore_permissions = True
			doc.insert()
			doc.submit()
			bom = doc.name
		out[item] = bom
	return out


def stock_up(company: str, items: dict, qty: float, day, remark: str = "") -> str:
	"""Opening Material Receipt into Stores at the start of `day` (before any planted movement of that day)."""
	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"purpose": "Material Receipt",
			"company": company,
			"remarks": remark,
			"items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse_for(company), "basic_rate": rate} for code, rate in items.items()],
		}
	)
	return _save_submit(doc, day, "00:01:00").name


def _save_submit(doc, day, time=None):
	doc.flags.ignore_permissions = True
	doc.flags.ignore_mandatory = False
	if doc.meta.has_field("set_posting_time"):
		doc.set_posting_time = 1
		doc.posting_date = getdate(day)
		if time:
			doc.posting_time = time
	doc.insert()
	doc.submit()
	return doc


# ---------------------------------------------------------------- manufacturing


def make_production_plan(company: str, item: str, bom: str, qty: float, day) -> str:
	day = getdate(day)
	doc = frappe.get_doc(
		{
			"doctype": "Production Plan",
			"company": company,
			"posting_date": day,
			"get_items_from": "Sales Order",
			"po_items": [
				{"item_code": item, "bom_no": bom, "planned_qty": qty, "warehouse": wh(company, "Finished Goods"), "planned_start_date": day, "stock_uom": "Nos"}
			],
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


def work_orders_from_plan(plan: str, day, skip_transfer: bool = False) -> list[str]:
	"""The plan's own `make_work_order` (header link Work Order.production_plan), then submitted on `day`."""
	doc = frappe.get_doc("Production Plan", plan)
	doc.flags.ignore_permissions = True
	doc.make_work_order()
	names = frappe.get_all("Work Order", filters={"production_plan": plan, "docstatus": 0}, pluck="name", order_by="creation asc")
	for name in names:
		wo = frappe.get_doc("Work Order", name)
		wo.flags.ignore_permissions = True
		_date_work_order(wo, day, skip_transfer)
		wo.save()
		wo.submit()
	return names


def _date_work_order(wo, day, skip_transfer: bool) -> None:
	day = getdate(day)
	wo.planned_start_date = day
	wo.planned_end_date = add_days(day, 5)
	wo.expected_delivery_date = add_days(day, 5)
	wo.skip_transfer = 1 if skip_transfer else 0
	wo.source_warehouse = warehouse_for(wo.company)
	wo.wip_warehouse = wh(wo.company, "Work In Progress")
	wo.fg_warehouse = wh(wo.company, "Finished Goods")


def make_work_order(company: str, item: str, bom: str, qty: float, day, skip_transfer: bool = False) -> str:
	"""A Work Order created from scratch (no plan, no sales order)."""
	day = getdate(day)
	wo = frappe.get_doc(
		{
			"doctype": "Work Order",
			"company": company,
			"production_item": item,
			"bom_no": bom,
			"qty": qty,
			"use_multi_level_bom": 0,
			"source_warehouse": warehouse_for(company),
			"wip_warehouse": wh(company, "Work In Progress"),
			"fg_warehouse": wh(company, "Finished Goods"),
			"skip_transfer": 1 if skip_transfer else 0,
			"planned_start_date": day,
		}
	)
	wo.flags.ignore_permissions = True
	wo.insert()
	_date_work_order(wo, day, skip_transfer)
	wo.save()
	wo.submit()
	return wo.name


def work_order_entry(work_order: str, purpose: str, day, time: str = "10:00:00") -> str:
	"""Stock Entry for the Work Order (`Material Transfer for Manufacture` or `Manufacture`) through ERPNext's own builder."""
	from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

	qty = frappe.db.get_value("Work Order", work_order, "qty")
	se = frappe.get_doc(make_stock_entry(work_order, purpose, qty))
	return _save_submit(se, day, time).name


# ---------------------------------------------------------------- inventory


def make_request(company: str, purpose: str, item: str, qty: float, day, source: str, target: str | None = None) -> str:
	"""A submitted Material Request of type Material Transfer / Material Issue."""
	day = getdate(day)
	row = {"item_code": item, "qty": qty, "schedule_date": add_days(day, 3)}
	if purpose == "Material Transfer":
		row.update(from_warehouse=source, warehouse=target)
	else:
		row.update(warehouse=source)
	doc = frappe.get_doc({"doctype": "Material Request", "material_request_type": purpose, "company": company, "transaction_date": day, "schedule_date": add_days(day, 3), "items": [row]})
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name


def entry_from_request(request: str, day, time: str = "11:00:00") -> str:
	from erpnext.stock.doctype.material_request.material_request import make_stock_entry

	return _save_submit(make_stock_entry(request), day, time).name


def make_move(company: str, purpose: str, item: str, qty: float, day, source: str, target: str | None = None, time: str = "11:00:00") -> str:
	"""A Stock Entry made straight (no request): Material Transfer between warehouses or Material Issue out of one."""
	row = {"item_code": item, "qty": qty, "s_warehouse": source}
	if target:
		row["t_warehouse"] = target
	doc = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": purpose, "purpose": purpose, "company": company, "items": [row]})
	return _save_submit(doc, day, time).name


def make_reconciliation(company: str, item: str, warehouse: str, qty: float, rate: float, day) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Stock Reconciliation",
			"company": company,
			"purpose": "Stock Reconciliation",
			"posting_date": getdate(day),
			"set_posting_time": 1,
			"posting_time": "16:00:00",
			"items": [{"item_code": item, "warehouse": warehouse, "qty": qty, "valuation_rate": rate}],
		}
	)
	return _save_submit(doc, day, "16:00:00").name
