# Copyright (c) 2026, Onebook and contributors
# For license information, please see license.txt
"""The OneBook Standard Catalog (standard §2.2, Plan 13): curated content per ERPNext major release.

Content lives in `seed/onebook/*.json`, versioned by `catalog.json` and loaded on migrate (`ensure_onebook_catalog`,
called from `seed.ensure_catalog`). It is append-only: rows are keyed and never reused, only retired. Sites never edit
catalog rows; designs make choices. Content loads only when the catalog's `erpnext_major` is the site's ERPNext major;
otherwise designs show the mismatch note and nothing curated is written. Curation is descriptive: it writes the
when-to-use fields of the seeded variants and never touches their steps (`Intel Variant Step`) or transitions.

A design records the catalog version it was built on (`Flowlane Process Map.intel_catalog_version`), and a stage-A
snapshot from schema 5 holds that version, so a later catalog release never moves a signed design.
"""

import json
from pathlib import Path

import frappe

SEED_DIR = Path(__file__).parent / "seed" / "onebook"
VERSION = "Intel Catalog Version"
VARIANT_FIELDS = ("recommendation", "when_to_use", "typical_settings")


def seed_catalog() -> dict:
	"""{version, erpnext_major, cycles, released_on, notes} of the catalog committed in this app."""
	return json.loads((SEED_DIR / "catalog.json").read_text())


def site_major() -> int | None:
	try:
		import erpnext
	except ImportError:
		return None
	try:
		return int(str(erpnext.__version__).split(".")[0])
	except ValueError:
		return None


def mismatch_note(seed: dict, major: int | None) -> str:
	return f"Catalog {seed['version']} is for ERPNext {seed['erpnext_major']}; this site runs {major if major is not None else 'no ERPNext'}"


def catalog_info() -> dict:
	"""The committed catalog against the site: version, erpnext_major, site_major, match (and the note when not)."""
	seed, major = seed_catalog(), site_major()
	match = major == seed["erpnext_major"]
	return {
		"version": seed["version"],
		"erpnext_major": seed["erpnext_major"],
		"site_major": major,
		"match": match,
		"cycles": list(seed.get("cycles") or []),
		"note": None if match else mismatch_note(seed, major),
	}


def curated_cycles() -> list[str]:
	return list(seed_catalog().get("cycles") or [])


def design_info(map: str) -> dict:
	"""What the designer shows: the design's catalog version, whether its cycle is curated, and any note."""
	info = catalog_info()
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_catalog_version"], as_dict=True) or frappe._dict()
	curated = bool(m.intel_cycle in info["cycles"] and info["match"])
	note = info["note"] or (None if curated else "Catalog not curated for this cycle")
	return {**info, "design_version": m.intel_catalog_version, "curated": curated, "note": note}


def design_catalog(map: str) -> dict:
	"""The stage-A `catalog` key (schema 5): the version the design was built on and that version's ERPNext major."""
	version = frappe.db.get_value("Flowlane Process Map", map, "intel_catalog_version")
	major = frappe.db.get_value(VERSION, version, "erpnext_major") if version else None
	return {"version": version or None, "erpnext_major": major}


def current_version() -> str | None:
	"""The catalog version a new design records: the committed one, when it is loaded on this site."""
	info = catalog_info()
	return info["version"] if info["match"] and frappe.db.exists(VERSION, info["version"]) else None


# ---------------------------------------------------------------- loading


def ensure_onebook_catalog() -> dict:
	"""Idempotent: the version row, curated variants and catalog steps, then each content loader. Returns
	{version, variants, settings, tests, migration, skipped}; `skipped` explains rows not loaded (never an error)."""
	seed, major = seed_catalog(), site_major()
	out = {"version": seed["version"], "variants": 0, "settings": 0, "tests": 0, "migration": 0, "skipped": []}
	if major != seed["erpnext_major"]:
		out["skipped"].append(mismatch_note(seed, major))
		return out
	_ensure_version(seed)
	rows = [r for c in seed["cycles"] for r in _rows(f"variants_{c.lower()}.json")]
	curated = curate_variants(rows, seed["version"])
	out["variants"] = curated["count"]
	out["skipped"] += curated["skipped"]
	_curate_steps(seed["cycles"], seed["version"])
	_backfill_designs(seed["version"])
	for key, load in _loaders():
		result = load(seed)
		out[key] = result.get("count", 0)
		out["skipped"] += result.get("skipped", [])
	return out


def _loaders() -> list:
	"""Catalog content after the variants: (result key, load(seed) -> {count, skipped})."""
	from flowlane.intel.acceptance import library
	from flowlane.intel.catalog import settings

	from flowlane.intel.register import inventories

	return [("settings", settings.load_seed), ("tests", library.load_seed), ("migration", inventories.load_seed)]


def rows_of(filename: str) -> list[dict]:
	return _rows(filename)


def _rows(filename: str) -> list[dict]:
	path = SEED_DIR / filename
	return json.loads(path.read_text()) if path.exists() else []


def _ensure_version(seed: dict) -> None:
	values = {"erpnext_major": seed["erpnext_major"], "cycles": ", ".join(seed.get("cycles") or []), "notes": seed.get("notes")}
	if frappe.db.exists(VERSION, seed["version"]):
		frappe.db.set_value(VERSION, seed["version"], values, update_modified=False)
		return
	frappe.get_doc(
		{"doctype": VERSION, "version": seed["version"], "status": "Released", "released_on": seed.get("released_on"), **values}
	).insert(ignore_permissions=True)


def curate_variants(rows: list[dict], version: str) -> dict:
	"""Write the descriptive fields onto the seeded variant `{cycle}-{variant_name}` (column writes only: its steps and
	`modified` stay as they are). A variant missing on the site, or one a consultant marked custom, is skipped."""
	out = {"count": 0, "skipped": []}
	for row in rows:
		name = f"{row['cycle']}-{row['variant_name']}"
		custom = frappe.db.get_value("Intel Variant", name, "custom")
		if custom is None:
			out["skipped"].append(f"Variant {name} is not seeded on this site")
			continue
		if custom:
			out["skipped"].append(f"Variant {name} is custom: left as the consultant made it")
			continue
		values = {f: row.get(f) or "" for f in VARIANT_FIELDS}
		frappe.db.set_value("Intel Variant", name, {**values, "curated": 1, "catalog_version": version}, update_modified=False)
		out["count"] += 1
	return out


def _curate_steps(cycles: list[str], version: str) -> None:
	"""Catalog step codes of curated cycles carry the catalog version; codes and titles never change (R68)."""
	for name in frappe.get_all("Intel Catalog Step", filters={"cycle": ["in", cycles], "client_specific": 0}, pluck="name"):
		frappe.db.set_value("Intel Catalog Step", name, "catalog_version", version, update_modified=False)


def _backfill_designs(version: str) -> None:
	"""Designs made before the catalog existed record the first version loaded (a column write: no hash moves)."""
	for name in frappe.get_all(
		"Flowlane Process Map", filters={"intel_role": ["is", "set"], "intel_catalog_version": ["is", "not set"]}, pluck="name"
	):
		frappe.db.set_value("Flowlane Process Map", name, "intel_catalog_version", version, update_modified=False)
