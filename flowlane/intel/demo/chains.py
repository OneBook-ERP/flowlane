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


def ensure_item(code: str = DEFAULT_ITEM, is_stock_item: int = 1) -> str:
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": is_stock_item,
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


# ---------------------------------------------------------------- single-document builders (demo generator)
# Each returns a submitted document name (or an inserted draft where the caller controls the submit), never commits.


def ensure_customer(name: str = "Demo Customer") -> str:
	if not frappe.db.exists("Customer", name):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Company",
				"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
				"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
			}
		).insert(ignore_permissions=True)
	return name


def _row(item, qty, warehouse, day, rate=None):
	row = {"item_code": item, "qty": qty, "warehouse": warehouse, "schedule_date": add_days(day, 7)}
	if rate is not None:
		row["rate"] = rate
	return row


def make_material_request(company: str, item: str, qty: float, day) -> str:
	day = getdate(day)
	doc = frappe.get_doc(
		{
			"doctype": "Material Request",
			"material_request_type": "Purchase",
			"company": company,
			"transaction_date": day,
			"schedule_date": add_days(day, 7),
			"items": [_row(item, qty, warehouse_for(company), day)],
		}
	)
	return _save_submit(doc, day, ()).name


def make_sales_order(company: str, customer: str, item: str, qty: float, rate: float, day, delivery=None) -> str:
	day = getdate(day)
	# The SO -> PO mapper inserts the PO dated today, so the SO's delivery date must not be before today.
	delivery = delivery or add_days(getdate(), 30)
	doc = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"company": company,
			"customer": customer,
			"transaction_date": day,
			"delivery_date": delivery,
			"items": [{**_row(item, qty, warehouse_for(company), day, rate), "delivery_date": delivery}],
		}
	)
	return _save_submit(doc, day, ()).name


def insert_purchase_order(company, supplier, item, qty, rate, day, mr: str | None = None, so: str | None = None):
	"""Insert (not submit) a PO: mapped from `mr` or `so` when given, otherwise a direct PO. Returns the draft doc."""
	day = getdate(day)
	if mr:
		po = make_purchase_order(mr)
	elif so:
		from erpnext.selling.doctype.sales_order.sales_order import make_purchase_order as po_from_so

		po = po_from_so(so, selected_items=[{"item_code": item, "supplier": supplier}])[0]
	else:
		po = _fresh_po(company, item, qty, warehouse_for(company), day)
	po.supplier, po.company, po.transaction_date, po.schedule_date = supplier, company, day, add_days(day, 7)
	for row in po.items:
		row.rate, row.schedule_date = rate, add_days(day, 7)
	po.flags.ignore_permissions = True
	po.insert() if po.is_new() else po.save()  # the SO mapper returns an already inserted draft
	return po


def make_receipt(po: str, day) -> str:
	return _save_submit(make_purchase_receipt(po), getdate(day), ("posting_date",)).name


def make_invoice(source_doctype: str, source: str, day) -> str:
	"""A Purchase Invoice from a Purchase Receipt or a Purchase Order (the skip-receipt path)."""
	day = getdate(day)
	if source_doctype == "Purchase Receipt":
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice as pi_from_pr

		pi = pi_from_pr(source)
	else:
		pi = make_purchase_invoice(source)
	pi.bill_no, pi.bill_date, pi.due_date = f"BILL-{source}", day, add_days(day, 30)
	return _save_submit(pi, day, ("posting_date",)).name


def make_payment(ref_doctype: str, ref_name: str, day) -> str:
	"""A Payment Entry against a Purchase Invoice, or an advance against a Purchase Order."""
	day = getdate(day)
	pe = get_payment_entry(ref_doctype, ref_name)
	pe.reference_no, pe.reference_date = f"REF-{ref_name}", day
	return _save_submit(pe, day, ("posting_date",)).name


def make_return(receipt: str, day) -> str:
	from erpnext.controllers.sales_and_purchase_return import make_return_doc

	return _save_submit(make_return_doc("Purchase Receipt", receipt), getdate(day), ("posting_date",)).name


def cancel_and_amend(invoice: str, day) -> str:
	"""Cancel a submitted Purchase Invoice and submit its amendment dated `day`; returns the new name."""
	old = frappe.get_doc("Purchase Invoice", invoice)
	old.flags.ignore_permissions = True
	old.cancel()
	new = frappe.copy_doc(old)
	new.amended_from, new.docstatus = old.name, 0
	for fresh, was in zip(new.items, old.items, strict=True):
		for link in ("purchase_order", "po_detail", "purchase_receipt", "pr_detail"):
			fresh.set(link, was.get(link))
	day = getdate(day)
	new.bill_no, new.bill_date, new.due_date = old.bill_no, day, add_days(day, 30)
	return _save_submit(new, day, ("posting_date",)).name


# ---------------------------------------------------------------- order-to-cash builders (demo generator)


def receive_stock(company: str, items, qty: float, day, rate: float = 40) -> str:
	"""Material Receipt of every item into the company's Stores warehouse (so Delivery Notes never go negative)."""
	day = getdate(day)
	warehouse = warehouse_for(company)
	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": company,
			"posting_date": day,
			"items": [{"item_code": i, "qty": qty, "t_warehouse": warehouse, "basic_rate": rate} for i in items],
		}
	)
	return _save_submit(doc, day, ("posting_date",)).name


def make_quotation(company: str, customer: str, item: str, qty: float, rate: float, day) -> str:
	day = getdate(day)
	doc = frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": customer,
			"company": company,
			"transaction_date": day,
			"valid_till": add_days(getdate(), 30),  # the mapper refuses an expired quotation, whatever its back-dated date
			"items": [{"item_code": item, "qty": qty, "rate": rate, "warehouse": warehouse_for(company)}],
		}
	)
	return _save_submit(doc, day, ()).name


def sales_order_from_quotation(quotation: str, day) -> str:
	from erpnext.selling.doctype.quotation.quotation import make_sales_order as so_from_quotation

	day = getdate(day)
	so = so_from_quotation(quotation)
	so.transaction_date, so.delivery_date = day, add_days(day, 7)
	for row in so.items:
		row.delivery_date = add_days(day, 7)
	return _save_submit(so, day, ()).name


def make_delivery(sales_order: str, day) -> str:
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

	return _save_submit(make_delivery_note(sales_order), getdate(day), ("posting_date",)).name


def make_sales_invoice(source_doctype: str, source: str, day) -> str:
	"""A Sales Invoice from a Delivery Note, or straight from a Sales Order (billed before delivery)."""
	day = getdate(day)
	if source_doctype == "Delivery Note":
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice as si_from
	else:
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice as si_from
	si = si_from(source)
	si.due_date = add_days(day, 30)
	return _save_submit(si, day, ("posting_date",)).name


def make_delivery_return(delivery_note: str, day) -> str:
	from erpnext.controllers.sales_and_purchase_return import make_return_doc

	return _save_submit(make_return_doc("Delivery Note", delivery_note), getdate(day), ("posting_date",)).name
