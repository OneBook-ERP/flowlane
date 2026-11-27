"""Link miner: turns transition link fields into Intel Doc Link rows (document pair -> transition)."""

import re

import frappe

from flowlane.intel.govern.keys import fingerprint

_IDENT = re.compile(r"^[A-Za-z0-9_]+$")
LINK_KINDS = ("Mapper", "Payment Reference", "Return", "Amend")
# Direct-link filters: ERPNext copies the PO/SO reference onto the invoice rows of a receipt/delivery, so a PO->PI (SO->SI)
# link only counts for rows that were NOT billed through the intermediate document.
DIRECT_ONLY = {
	("Purchase Order", "Purchase Invoice"): "purchase_receipt",
	("Sales Order", "Sales Invoice"): "delivery_note",
}
_FIELDS = ["name", "from_doctype", "to_doctype", "kind", "link_child_doctype", "link_field", "condition_text"]


def mine_links(since: str | None = None) -> dict:
	"""Write Doc Links for every active, mineable transition. Idempotent; `since` limits to parents modified on/after it."""
	stats = {"transitions": 0, "scanned": 0, "created": 0, "existing": 0}
	for (from_dt, to_dt, kind), group in _groups().items():
		stored = group[0]  # first by name; governance matches by (from, to, kind), so which fingerprint is stored is immaterial
		stats["transitions"] += len(group)
		known = set(
			frappe.get_all("Intel Doc Link", filters={"from_doctype": from_dt, "to_doctype": to_dt}, pluck="fingerprint", limit_page_length=0)
		)
		for tr in group:
			for pair in _pairs(tr, since):
				stats["scanned"] += 1
				_write_link(stored.name, pair, known, stats)
		if (from_dt, to_dt) in DIRECT_ONLY:
			stats["stale"] = stats.get("stale", 0) + _drop_stale(from_dt, to_dt, group)
	return stats


def _drop_stale(from_dt: str, to_dt: str, group: list) -> int:
	"""Delete links of a direct-only pair that no longer qualify (full scan: staleness is not limited by `since`)."""
	keep = {(p["from_name"], p["to_name"]) for tr in group for p in _pairs(tr, None)}
	rows = frappe.get_all(
		"Intel Doc Link", filters={"from_doctype": from_dt, "to_doctype": to_dt}, fields=["name", "from_name", "to_name"], limit_page_length=0
	)
	stale = [r.name for r in rows if (r.from_name, r.to_name) not in keep]
	if stale:  # plain delete: mined rows have no dependants, and per-row delete_doc would queue a job each
		frappe.db.delete("Intel Doc Link", {"name": ["in", stale]})
	return len(stale)


def _groups() -> dict:
	rows = frappe.get_all(
		"Intel Transition",
		filters={"active": 1, "kind": ["in", LINK_KINDS], "link_child_doctype": ["is", "set"], "link_field": ["is", "set"]},
		fields=_FIELDS,
		order_by="name asc",
	)
	groups: dict = {}
	for tr in rows:
		if _mineable(tr):
			groups.setdefault((tr.from_doctype, tr.to_doctype, tr.kind), []).append(tr)
	return groups


def _mineable(tr) -> bool:
	if not all(frappe.db.exists("DocType", d) for d in (tr.from_doctype, tr.to_doctype, tr.link_child_doctype)):
		return False
	return frappe.get_meta(tr.link_child_doctype).has_field(tr.link_field)


def _doctype_field(tr) -> str | None:
	"""Payment References carry the source doctype in a sibling column, named in condition_text as `doctype_field=<col>`."""
	text = tr.condition_text or ""
	if text.startswith("doctype_field="):
		field = text.split("=", 1)[1].strip()
	else:
		field = frappe.db.get_value(
			"Intel Link Spec", {"child_doctype": tr.link_child_doctype, "name_field": tr.link_field, "kind": tr.kind}, "doctype_field"
		)
	if field and _IDENT.match(field) and frappe.get_meta(tr.link_child_doctype).has_field(field):
		return field
	if field:
		frappe.logger("flowlane_intel").warning(f"Skipping transition {tr.name}: invalid doctype_field {field!r}")
	return None


def _pairs(tr, since):
	child, to_dt = tr.link_child_doctype, tr.to_doctype
	is_child = frappe.get_meta(child).istable
	conds = [f"c.`{tr.link_field}` is not null", f"c.`{tr.link_field}` != ''", "p.docstatus != 2"]
	values: dict = {}
	if is_child:
		conds.append("c.parenttype = %(to_dt)s")
		values["to_dt"] = to_dt
	if tr.kind == "Payment Reference":
		dt_field = _doctype_field(tr)
		if not dt_field:
			return []
		conds.append(f"c.`{dt_field}` = %(from_dt)s")
		values["from_dt"] = tr.from_doctype
	direct = DIRECT_ONLY.get((tr.from_doctype, to_dt))
	if direct and is_child and frappe.get_meta(child).has_field(direct):
		conds.append(f"ifnull(c.`{direct}`, '') = ''")
	if since:
		conds.append("p.modified >= %(since)s")
		values["since"] = since
	join = "c.parent = p.name" if is_child else "c.name = p.name"
	company = "p.company" if frappe.get_meta(to_dt).has_field("company") else "null"
	rows = frappe.db.sql(
		f"""select distinct p.name as to_name, c.`{tr.link_field}` as from_name, {company} as company
		from `tab{child}` c join `tab{to_dt}` p on {join}
		join `tab{tr.from_doctype}` f on f.name = c.`{tr.link_field}`
		where {" and ".join(conds)}""",
		values,
		as_dict=True,
	)
	for row in rows:
		row.update(from_dt=tr.from_doctype, to_dt=to_dt)
	return rows


def _write_link(transition: str, pair, known: set, stats: dict) -> None:
	fp = fingerprint(pair["from_dt"], pair["from_name"], pair["to_dt"], pair["to_name"])
	if fp in known:
		stats["existing"] += 1
		return
	known.add(fp)
	try:
		frappe.get_doc(
			{
				"doctype": "Intel Doc Link",
				"from_doctype": pair["from_dt"],
				"from_name": pair["from_name"],
				"to_doctype": pair["to_dt"],
				"to_name": pair["to_name"],
				"transition": transition,
				"company": pair["company"],
			}
		).insert(ignore_permissions=True)
		stats["created"] += 1
	except frappe.UniqueValidationError:
		stats["existing"] += 1
