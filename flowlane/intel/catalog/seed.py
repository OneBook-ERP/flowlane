# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""Load the curated Process Intel catalogue (cycles, links, setting gates, phrases)."""

import json
from pathlib import Path

import frappe

from flowlane.intel.catalog.variants import find_transition
from flowlane.intel.register.stepcodes import load_seed

SEED_DIR = Path(__file__).parent / "seed"

# seed file -> (DocType, natural key fields)
CATALOG = {
	"cycles.json": ("Intel Cycle", ("cycle_name",)),
	"link_specs.json": ("Intel Link Spec", ("child_doctype", "name_field", "kind", "cycle")),
	"setting_gates.json": (
		"Intel Setting Gate",
		("settings_doctype", "fieldname", "from_doctype", "to_doctype"),
	),
	"phrases.json": ("Intel Phrase", ("pattern",)),
}


def ensure_catalog() -> dict:
	"""Upsert seed rows by natural key; rows flagged custom are left alone."""
	counts = {}
	for filename, (doctype, key_fields) in CATALOG.items():
		rows = json.loads((SEED_DIR / filename).read_text())
		counts[doctype] = sum(_upsert(doctype, key_fields, row) for row in rows)
	counts["Intel Variant"] = _load_variants()
	_retire_variants()
	counts["Intel Catalog Step"] = load_seed()
	from flowlane.intel.catalog.onebook import ensure_onebook_catalog

	counts["OneBook Catalog"] = ensure_onebook_catalog()
	return counts


# Seeded variants withdrawn from the catalogue (non-custom rows are deleted; signed packs keep their frozen snapshot).
# HTP "Manual bank payment": a bank entry with no payroll reference belongs to no cycle (nodes.CHILD_FILTERS), so the
# variant could be designed but never measured.
RETIRED_VARIANTS = (("HTP", "Manual bank payment"),)


def _retire_variants() -> None:
	for cycle, variant in RETIRED_VARIANTS:
		for name in frappe.get_all("Intel Variant", filters={"cycle": cycle, "variant_name": variant, "custom": 0}, pluck="name"):
			frappe.delete_doc("Intel Variant", name, force=True, ignore_permissions=True)


def _load_variants() -> int:
	"""Variants resolve against extracted transitions, so an extraction must exist first."""
	if not frappe.db.exists("Intel Extractor Run", {"status": "Done"}):
		from flowlane.intel.extract.runner import run_extraction

		try:
			run_extraction()
		except Exception:
			frappe.log_error(title="Intel extraction failed; variants not loaded")
			return 0
	rows = [row for path in sorted(SEED_DIR.glob("variants_*.json")) for row in json.loads(path.read_text())]
	for row in rows:
		for step in row["steps"]:
			step["transition"] = find_transition(step["from_doctype"], step["to_doctype"], step["kind"], step.get("method"))[0]
	return sum(_upsert("Intel Variant", ("cycle", "variant_name"), row) for row in rows)


def _upsert(doctype: str, key_fields: tuple, row: dict) -> int:
	"""Links are not validated: a cycle of an app that is not installed (HTP / EXP without hrms) is still seeded, and the
	graph, extraction and mining leave its missing DocTypes out."""
	filters = {field: row.get(field) or "" for field in key_fields}
	name = frappe.db.get_value(doctype, filters)
	if not name:
		doc = frappe.get_doc({"doctype": doctype, **row})
		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
		return 1
	doc = frappe.get_doc(doctype, name)
	if doc.get("custom"):
		return 0
	doc.update(row)
	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)
	return 1
