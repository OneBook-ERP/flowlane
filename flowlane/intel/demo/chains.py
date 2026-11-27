"""Generic ERPNext document-chain builders (MR -> PO -> PR -> PI -> PE) for tests and the demo generator.

Nothing here commits. Masters (supplier, item) are created if missing and are plain DB rows in the caller's
transaction, so test callers keep them rolled back; the demo generator commits at its own boundaries.
"""

import frappe
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_invoice, make_purchase_receipt
from erpnext.stock.doctype.material_request.material_request import make_purchase_order

STAGES = ("mr", "po", "pr", "pi", "pe")
DEFAULT_SUPPLIER = "_Intel Chain Supplier"
DEFAULT_ITEM = "_Intel Chain Item"


def ensure_supplier(name: str = DEFAULT_SUPPLIER) -> str:
	if not frappe.db.exists("Supplier", name):
		frappe.get_doc(
			{"doctype": "Supplier", "supplier_name": name, "supplier_group": "Local", "supplier_type": "Company"}
		).insert(ignore_permissions=True)
	return name


def ensure_item(code: str = DEFAULT_ITEM) -> str:
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert(ignore_permissions=True)
	return code


def warehouse_for(company: str) -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	return f"Stores - {abbr}"


def _save_submit(doc, posting_date, date_fields: tuple[str, ...]):
	for fieldname in date_fields:
		doc.set(fieldname, posting_date)
	if doc.meta.has_field("set_posting_time"):
		doc.set_posting_time = 1
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc


def build_p2p_chain(
	company: str,
	supplier: str | None = None,
	item: str | None = None,
	qty: float = 10,
	rate: float = 100,
	start=None,
	step_days: int = 1,
	stages: tuple[str, ...] = STAGES,
) -> dict:
	"""Create and submit the requested stages in order; returns {stage: docname}.

	`stages` is a prefix-ordered subset of STAGES; `pe` pays the invoice so it needs `pi`. Posting dates advance
	by `step_days` per stage from `start` (default: today), which gives generated data realistic ageing.
	"""
	supplier = ensure_supplier(supplier or DEFAULT_SUPPLIER)
	item = ensure_item(item or DEFAULT_ITEM)
	warehouse = warehouse_for(company)
	day = getdate(start)
	out: dict = {}

	def next_day():
		nonlocal day
		current = day
		day = add_days(day, step_days)
		return current

	mr = None
	if "mr" in stages:
		d = next_day()
		mr = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Purchase",
				"company": company,
				"transaction_date": d,
				"schedule_date": add_days(d, 7),
				"items": [{"item_code": item, "qty": qty, "warehouse": warehouse, "schedule_date": add_days(d, 7)}],
			}
		)
		out["mr"] = _save_submit(mr, d, ()).name

	po = None
	if "po" in stages:
		d = next_day()
		po = make_purchase_order(out["mr"]) if mr else _fresh_po(company, item, qty, warehouse, d)
		po.supplier = supplier
		po.company = company
		for row in po.items:
			row.rate = rate
			row.schedule_date = add_days(d, 7)
		po.schedule_date = add_days(d, 7)
		out["po"] = _save_submit(po, d, ("transaction_date",)).name

	pr = None
	if "pr" in stages:
		d = next_day()
		pr = make_purchase_receipt(out["po"])
		out["pr"] = _save_submit(pr, d, ("posting_date",)).name

	if "pi" in stages:
		d = next_day()
		if pr:
			from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice as pi_from_pr

			pi = pi_from_pr(out["pr"])
		else:
			pi = make_purchase_invoice(out["po"])
		pi.bill_no = f"BILL-{out.get('po', '')}"
		pi.bill_date = d
		pi.due_date = add_days(d, 30)
		out["pi"] = _save_submit(pi, d, ("posting_date",)).name

	if "pe" in stages:
		d = next_day()
		pe = get_payment_entry("Purchase Invoice", out["pi"])
		pe.reference_no = f"REF-{out['pi']}"
		pe.reference_date = d
		out["pe"] = _save_submit(pe, d, ("posting_date",)).name
	return out


def _fresh_po(company, item, qty, warehouse, day):
	return frappe.get_doc(
		{
			"doctype": "Purchase Order",
			"company": company,
			"transaction_date": day,
			"schedule_date": add_days(day, 7),
			"items": [{"item_code": item, "qty": qty, "warehouse": warehouse, "schedule_date": add_days(day, 7)}],
		}
	)


def total_of(doctype: str, name: str) -> float:
	return flt(frappe.db.get_value(doctype, name, "grand_total"))
