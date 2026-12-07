"""Migrate Plan 1–10 Intel Gap rows into the requirement register (Plan 11 Task 3, R69, R70).

Every gap without a requirement becomes one Intel Requirement (source Migrated, Must — it was signed scope —, Gap) and
the row itself its element `<req_id>-G1`, flagged `legacy`. Only new fields are written (`frappe.db.set_value`): the four
fields schema-1/2 snapshots froze (map_step, gap_type, title, acceptance_test) are never touched, so every signed pack
and every unedited design rebuilds to its hash.
"""

import re

import frappe

from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import fixtypes, ids
from flowlane.intel.register.requirement import GAP, REQUIREMENT

MIGRATING_FLAG = "intel_register_migrating"


def migrate_gaps(map: str | None = None) -> dict:
	"""Idempotent: rows that already have a requirement are skipped."""
	filters = {"requirement": ["is", "not set"]}
	if map:
		filters["process_map"] = map
	rows = frappe.get_all(GAP, filters=filters, fields=["name", "process_map", "map_step", "gap_type", "title"], order_by="creation asc, name asc")
	out = {"requirements": 0, "elements": 0, "codes_created": [], "fix_type_needed": [], "skipped": []}
	previous = frappe.flags.get(MIGRATING_FLAG)
	frappe.flags[MIGRATING_FLAG] = True
	try:
		with intel_write():
			for row in rows:
				_migrate(row, out)
	finally:
		frappe.flags[MIGRATING_FLAG] = previous
	return out


def _migrate(row, out: dict) -> None:
	m = frappe.db.get_value("Flowlane Process Map", row.process_map, ["intel_cycle", "intel_company"], as_dict=True)
	if not m or not m.intel_cycle or not m.intel_company:
		frappe.db.set_value(GAP, row.name, "legacy", 1, update_modified=False)
		out["skipped"].append(row.name)
		return
	_ensure_code(m.intel_company, out)
	req = frappe.get_doc(
		{
			"doctype": REQUIREMENT,
			"process_map": row.process_map,
			"map_step": row.map_step,
			"story": row.title,
			"moscow": "Must",
			"disposition": "Gap",
			"source": "Migrated",
		}
	)
	req.flags.ignore_links = True
	req.insert(ignore_permissions=True)
	fix_type = fixtypes.LEGACY_FIX_TYPE.get(row.gap_type)
	values = {
		"legacy": 1,
		"requirement": req.name,
		"gap_id": ids.next_gap_id(req.name),
		"fix_type": fix_type,
		"tier": fixtypes.default_tier(fix_type) if fix_type else None,
		"size": fixtypes.default_size(fix_type) if fix_type else None,
		"approval_status": "Proposed",
	}
	frappe.db.set_value(GAP, row.name, values, update_modified=False)
	out["requirements"] += 1
	out["elements"] += 1
	if not fix_type:
		out["fix_type_needed"].append(values["gap_id"])


def _ensure_code(company: str, out: dict) -> str:
	settings = "Intel Settings"
	found = frappe.db.get_value("Intel Client Code", {"parent": settings, "parenttype": settings, "company": company}, "client_code")
	if found:
		return found
	taken = set(frappe.get_all("Intel Client Code", filters={"parent": settings}, pluck="client_code"))
	code = default_code(company, frappe.db.get_value("Company", company, "abbr"), taken)
	doc = frappe.get_single(settings)
	doc.append("client_codes", {"company": company, "client_code": code})
	doc.save(ignore_permissions=True)
	out["codes_created"].append(f"{company}: {code}")
	return code


def default_code(company: str, abbr: str | None, taken: set) -> str:
	"""Company.abbr upper-cased when it is a valid, free code; else the first 3 letters of the name plus a digit."""
	candidate = (abbr or "").upper()
	if re.match(ids.CODE_RE, candidate) and candidate not in ids.RESERVED and candidate not in taken:
		return candidate
	letters = re.sub(r"[^A-Z]", "", company.upper())[:3].ljust(3, "X")
	n = 1
	while f"{letters}{n}" in taken:
		n += 1
	return f"{letters}{n}"
