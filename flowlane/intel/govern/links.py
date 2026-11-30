"""Link miner: turns transition link fields into Intel Doc Link rows (document pair -> transition)."""

import re

import frappe

from flowlane.intel.govern.keys import fingerprint
from flowlane.intel.govern.cases import owner_company, reset_run_caches
from flowlane.intel.nodes import COMPANY_OWNER_FIELDS, discriminator_fields

_IDENT = re.compile(r"^[A-Za-z0-9_]+$")
# Mining priority: a pair reachable by several kinds is stored under the first kind listed, so its kind is deterministic.
# Code is last: a pair a mapper or link spec also explains keeps that kind. Only custom-app Code edges are mined (core
# hand-built documents are already covered by link specs, and mining them would add links no signed design expects).
LINK_KINDS = ("Mapper", "Header Link", "Payment Reference", "Return", "Amend", "Code")
DOCTYPE_FIELD_KINDS = ("Payment Reference", "Header Link", "Code")  # Code: a Dynamic Link written by a custom app  # kinds whose rows may be filtered on a sibling doctype column
# Direct-link filters: ERPNext copies the PO/SO reference onto the invoice rows of a receipt/delivery, so a PO->PI (SO->SI)
# link only counts for rows that were NOT billed through the intermediate document.
DIRECT_ONLY = {
	("Purchase Order", "Purchase Invoice"): "purchase_receipt",
	("Sales Order", "Sales Invoice"): "delivery_note",
}
# Row filters per (child table, link field): HRMS lists every outstanding advance of the employee on a claim, with
# allocated_amount 0 for those it does not settle; only a row that settles part of the advance links advance -> claim.
ROW_FILTERS = {("Expense Claim Advance", "employee_advance"): "ifnull(c.`allocated_amount`, 0) > 0"}
_FIELDS = ["name", "from_doctype", "to_doctype", "kind", "link_child_doctype", "link_field", "condition_text", "is_custom_app"]


def mine_links(since: str | None = None) -> dict:
	"""Write Doc Links for every active, mineable transition. Idempotent; `since` limits to parents modified on/after it.

	A DocType some cycle sub-types (Stock Entry.purpose) gets its end's sub-type stored on the link (`from_subtype` /
	`to_subtype`), read from the documents in the same query; an existing link whose documents changed sub-type is updated.
	"""
	stats = {"transitions": 0, "scanned": 0, "created": 0, "existing": 0}
	reset_run_caches()  # owner -> company, read once per run
	fields = discriminator_fields()
	for (from_dt, to_dt, kind), group in sorted(_groups().items(), key=lambda g: LINK_KINDS.index(g[0][2])):
		stored = group[0]  # first by name; governance matches by (from, to, kind), so which fingerprint is stored is immaterial
		stats["transitions"] += len(group)
		known = _known(from_dt, to_dt)
		for tr in group:
			for pair in _pairs(tr, since, fields):
				stats["scanned"] += 1
				_write_link(stored.name, pair, known, stats)
		if (from_dt, to_dt) in DIRECT_ONLY:
			stats["stale"] = stats.get("stale", 0) + _drop_stale(from_dt, to_dt, group)
	if since is None:
		stats["pruned"] = prune_missing()
	return stats


def prune_missing() -> int:
	"""Full run: delete links whose source or target no longer exists, or whose name now belongs to another document
	(a deleted newest document rewinds its naming series, so the next one reuses the name: a different creation)."""
	pruned = 0
	for side in ("from", "to"):
		for doctype in frappe.db.sql_list(f"select distinct `{side}_doctype` from `tabIntel Doc Link`"):
			if not frappe.db.exists("DocType", doctype):
				continue
			names = frappe.db.sql_list(
				f"""select l.name from `tabIntel Doc Link` l left join `tab{doctype}` d on d.name = l.`{side}_name`
				and (l.`{side}_creation` is null or d.creation = l.`{side}_creation`)
				where l.`{side}_doctype` = %s and d.name is null""",
				doctype,
			)
			for i in range(0, len(names), 1000):
				frappe.db.delete("Intel Doc Link", {"name": ["in", names[i : i + 1000]]})
			pruned += len(names)
	return pruned


def _known(from_dt: str, to_dt: str) -> dict:
	"""fingerprint -> (name, from_subtype, to_subtype, from_creation, to_creation, company) of the stored links of a pair."""
	rows = frappe.get_all(
		"Intel Doc Link",
		filters={"from_doctype": from_dt, "to_doctype": to_dt},
		fields=["name", "fingerprint", "from_subtype", "to_subtype", "from_creation", "to_creation", "company"],
		limit_page_length=0,
	)
	return {r.fingerprint: (r.name, r.from_subtype or None, r.to_subtype or None, r.from_creation, r.to_creation, r.company) for r in rows}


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
	if tr.kind == "Code" and not tr.is_custom_app:
		return False
	if not all(frappe.db.exists("DocType", d) for d in (tr.from_doctype, tr.to_doctype, tr.link_child_doctype)):
		return False
	return frappe.get_meta(tr.link_child_doctype).has_field(tr.link_field)


def _doctype_field(tr) -> str | None:
	"""Payment References (and Header Links with a discriminator) carry the source doctype in a sibling column, named in condition_text as `doctype_field=<col>`."""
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


def _pairs(tr, since, subtype_fields: dict | None = None):
	child, to_dt = tr.link_child_doctype, tr.to_doctype
	is_child = frappe.get_meta(child).istable
	conds = [f"c.`{tr.link_field}` is not null", f"c.`{tr.link_field}` != ''", "p.docstatus != 2"]
	values: dict = {}
	if is_child:
		conds.append("c.parenttype = %(to_dt)s")
		values["to_dt"] = to_dt
	if tr.kind in DOCTYPE_FIELD_KINDS:
		dt_field = _doctype_field(tr)
		# a Payment Reference, or a Code edge that names its discriminator, is never mined unfiltered
		if not dt_field and (tr.kind == "Payment Reference" or (tr.kind == "Code" and tr.condition_text)):
			return []
	if tr.kind in DOCTYPE_FIELD_KINDS and dt_field:
		conds.append(f"c.`{dt_field}` = %(from_dt)s")
		values["from_dt"] = tr.from_doctype
	row_filter = ROW_FILTERS.get((child, tr.link_field))
	if row_filter:
		conds.append(row_filter)
	direct = DIRECT_ONLY.get((tr.from_doctype, to_dt))
	if direct and is_child and frappe.get_meta(child).has_field(direct):
		conds.append(f"ifnull(c.`{direct}`, '') = ''")
	if since:
		conds.append("p.modified >= %(since)s")
		values["since"] = since
	join = "c.parent = p.name" if is_child else "c.name = p.name"
	company = "p.company" if frappe.get_meta(to_dt).has_field("company") else "null"
	owner = _owner_column(to_dt)
	from_sub = _subtype_column("f", tr.from_doctype, subtype_fields)
	to_sub = _subtype_column("p", to_dt, subtype_fields)
	rows = frappe.db.sql(
		f"""select distinct p.name as to_name, c.`{tr.link_field}` as from_name, {company} as company,
		{from_sub} as from_subtype, {to_sub} as to_subtype, {owner} as owner_user,
		f.creation as from_creation, p.creation as to_creation
		from `tab{child}` c join `tab{to_dt}` p on {join}
		join `tab{tr.from_doctype}` f on f.name = c.`{tr.link_field}`
		where {" and ".join(conds)}""",
		values,
		as_dict=True,
	)
	for row in rows:
		row.update(from_dt=tr.from_doctype, to_dt=to_dt)
		if owner != "null":
			row["company"] = owner_company(row.pop("owner_user"), row["to_creation"])
	return rows


def _owner_column(doctype: str) -> str:
	"""A target without a company field (CRM Deal) takes its owner's company (R48); else no owner is read."""
	if doctype not in COMPANY_OWNER_FIELDS or frappe.get_meta(doctype).has_field("company"):
		return "null"
	field = COMPANY_OWNER_FIELDS[doctype]
	return f"ifnull(p.`{field}`, p.owner)" if frappe.get_meta(doctype).has_field(field) else "p.owner"


def _subtype_column(alias: str, doctype: str, subtype_fields: dict | None) -> str:
	field = (subtype_fields or {}).get(doctype)
	if field and _IDENT.match(field) and frappe.get_meta(doctype).has_field(field):
		return f"{alias}.`{field}`"
	return "null"


def _write_link(transition: str, pair, known: dict, stats: dict) -> None:
	"""Insert a new link; refresh a known one's sub-types and, when the name now belongs to another document (other
	creation), its creations and company. Older rows without creations get them filled in."""
	fp = fingerprint(pair["from_dt"], pair["from_name"], pair["to_dt"], pair["to_name"])
	values = {
		"from_subtype": pair.get("from_subtype") or None,
		"to_subtype": pair.get("to_subtype") or None,
		"from_creation": pair.get("from_creation"),
		"to_creation": pair.get("to_creation"),
	}
	if fp in known:
		stats["existing"] += 1
		name, from_sub, to_sub, from_c, to_c, company = known[fp]
		stored = {"from_subtype": from_sub, "to_subtype": to_sub, "from_creation": from_c, "to_creation": to_c}
		changed = {k: v for k, v in values.items() if str(stored[k] or "") != str(v or "")}
		if changed.keys() & {"from_creation", "to_creation"} and (from_c or to_c):
			changed.update(company=pair["company"], transition=transition)  # another document under a reused name
		if changed and name:
			frappe.db.set_value("Intel Doc Link", name, changed, update_modified=False)
			known[fp] = (name, values["from_subtype"], values["to_subtype"], values["from_creation"], values["to_creation"], changed.get("company", company))
		return
	known[fp] = (None, values["from_subtype"], values["to_subtype"], values["from_creation"], values["to_creation"], pair["company"])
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
				**values,
			}
		).insert(ignore_permissions=True)
		stats["created"] += 1
	except frappe.UniqueValidationError:
		stats["existing"] += 1
