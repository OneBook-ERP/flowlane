"""Gap fix types (standard §4) and the pure fix-type proposal (R74, R79).

Preference order = upgrade risk, low to high = dict order of FIX_TYPES. One gap element must cover every business need
it carries, so the proposal is the riskiest code among the needs: the highest lowest-tier first, then the later code in
table order (the table lists I1/I2/D1/D2/M1 after X3, so table order alone would let a webhook outrank custom code);
more than one distinct code hints that the element could be split into cheaper ones.
"""

from typing import NamedTuple


class FixType(NamedTuple):
	code: str
	label: str
	tiers: tuple[str, ...]
	sizes: tuple[str, ...]


def _ft(code, label, tiers, sizes):
	return code, FixType(code, label, tuple(tiers), tuple(sizes))


FIX_TYPES: dict[str, FixType] = dict(
	[
		_ft("S0", "Standard, use as is", ["T0"], ["0"]),
		_ft("S1", "Standard setting / master config", ["T0"], ["XS"]),
		_ft("P1", "Process change by client (adopt standard)", ["T0"], ["XS"]),
		_ft("C1", "Permissions / role profile / user permission", ["T0"], ["XS", "S"]),
		_ft("C2", "Property Setter (Customize Form)", ["T1"], ["XS"]),
		_ft("C3", "Custom Field", ["T1"], ["XS", "S"]),
		_ft("C4", "Workflow", ["T1"], ["S"]),
		_ft("C5", "Notification / Assignment Rule / Auto Repeat", ["T1"], ["XS", "S"]),
		_ft("C6", "Print Format / Letter Head", ["T1"], ["S", "M"]),
		_ft("C7", "Report / dashboard (builder T1; query/script T2)", ["T1", "T2"], ["S", "M"]),
		_ft("X1", "Client Script (UX only, never sole enforcement)", ["T2"], ["S"]),
		_ft("X2", "Server Script", ["T2"], ["S", "M"]),
		_ft("X3", "Custom app code (hooks, overrides, new DocTypes)", ["T3"], ["M", "L", "XL"]),
		_ft("I1", "Integration via standard connector / webhook / import", ["T1", "T2"], ["S", "M"]),
		_ft("I2", "Integration via custom API / middleware", ["T3"], ["L", "XL"]),
		_ft("D1", "Data migration via standard Data Import", ["T0"], ["S", "M"]),
		_ft("D2", "Data migration via scripted transform", ["T2", "T3"], ["M", "L"]),
		_ft("M1", "Marketplace / third-party app", ["T2"], ["S"]),
	]
)
ONGOING_NOTE = {"M1": "plus ongoing licence / maintenance"}
TIERS = ("T0", "T1", "T2", "T3")
SIZES = ("0", "XS", "S", "M", "L", "XL")
SIZE_HOURS = {"0": 0, "XS": 1, "S": 5, "M": 16, "L": 52, "XL": 80}
T3 = "T3"

# gap_type (Plan 1–10 Intel Gap) <-> fix type
LEGACY_FIX_TYPE = {
	"Custom Field": "C3",
	"Print Format": "C6",
	"Custom DocType": "X3",
	"Workflow": "C4",
	"Report": "C7",
	"Notification": "C5",
	"Integration": "I1",
	"Other": None,
}
LEGACY_GAP_TYPE = {"C3": "Custom Field", "C6": "Print Format", "X3": "Custom DocType", "C4": "Workflow", "C7": "Report", "C5": "Notification", "I1": "Integration", "I2": "Integration"}

NEEDS = {
	"use_standard": "S0",
	"setting": "S1",
	"process_change": "P1",
	"permission": "C1",
	"field_mandatory": "C2",
	"field_property": "C2",
	"new_field": "C3",
	"approval": "C4",
	"alert": "C5",
	"assignment": "C5",
	"recurring": "C5",
	"print": "C6",
	"report": "C7",
	"ux_hint": "X1",
	"validation": "X2",
	"cross_doc_automation": "X3",
	"new_doctype": "X3",
	"integration_standard": "I1",
	"integration_custom": "I2",
	"data_import": "D1",
	"data_transform": "D2",
	"marketplace": "M1",
}
NEED_LABELS = {
	"use_standard": "Use the standard as is",
	"setting": "A setting or master",
	"process_change": "Client adopts the standard process",
	"permission": "Who may see or do it",
	"field_mandatory": "Make a field mandatory",
	"field_property": "Change a field (label, default, hidden …)",
	"new_field": "Capture a new field",
	"approval": "An approval step",
	"alert": "Tell someone (alert)",
	"assignment": "Assign work to someone",
	"recurring": "Repeat a document on a schedule",
	"print": "A printed or emailed document",
	"report": "A report or dashboard",
	"ux_hint": "A screen hint or shortcut",
	"validation": "Block a wrong entry (rule)",
	"cross_doc_automation": "Create or update another document automatically",
	"new_doctype": "A new kind of record",
	"integration_standard": "Exchange data via a standard connector",
	"integration_custom": "Exchange data via a custom interface",
	"data_import": "Load data with the standard import",
	"data_transform": "Load data that needs transforming",
	"marketplace": "Install a marketplace / third-party app",
}

ORDER = {code: i for i, code in enumerate(FIX_TYPES)}
CONFIGURED_RULE_ORIGINS = ("Configured",)
CODE_RULE_ORIGINS = ("Custom", "Hook", "Created by code")


def default_tier(code: str) -> str:
	return FIX_TYPES[code].tiers[0]


def tier_allowed(code: str, tier: str) -> bool:
	return tier in FIX_TYPES[code].tiers


def size_warning(code: str, size: str) -> str | None:
	"""Outside the fix type's band is a warning, not a block; XL always asks for a change request."""
	if not code or not size or code not in FIX_TYPES:
		return None
	if size == "XL":
		return "XL (> 10 days): re-quote as a change request"
	if size not in FIX_TYPES[code].sizes:
		return f"{size} is outside the usual size of {code} ({', '.join(FIX_TYPES[code].sizes)})"
	return None


def default_size(code: str) -> str:
	return FIX_TYPES[code].sizes[0]


def need_from_item(item: dict) -> str | None:
	"""Business need behind one step-card customisation (`card.customisations()` row: key, kind, label, origin, source)."""
	kind, origin, label = item.get("kind") or "", item.get("origin") or "", (item.get("label") or "").lower()
	if kind == "Property Setter":
		return "field_mandatory" if ": reqd " in label or ": mandatory_depends_on " in label else "field_property"
	if kind.startswith("Rule"):
		if origin in CODE_RULE_ORIGINS:
			return "cross_doc_automation"
		return "validation"
	return EVIDENCE_NEEDS.get(kind)


EVIDENCE_NEEDS = {
	"Custom Field": "new_field",
	"Workflow": "approval",
	"Notification": "alert",
	"Assignment Rule": "assignment",
	"Auto Repeat": "recurring",
	"Print Format": "print",
	"Client Script": "ux_hint",
	"Field rule (JS)": "ux_hint",
	"Button": "ux_hint",
	"Server Script": "validation",
	"Custom DocPerm": "permission",
	"User Permission": "permission",
	"Webhook": "integration_standard",
	"Naming Rule": "setting",
	"Accounting Dimension": "setting",
	"Hook": "cross_doc_automation",
	"Override": "cross_doc_automation",
	"Created by code": "cross_doc_automation",
}


def needs_from_evidence(items: list[dict]) -> list[str]:
	"""Distinct needs of the given customisation items, in fix-type preference order."""
	needs = {n for n in (need_from_item(i) for i in items) if n}
	return sorted(needs, key=lambda n: (ORDER[NEEDS[n]], n))


def propose_fix_type(needs: list[str], evidence: list[dict] = ()) -> dict | None:
	"""{code, tier, size, basis, split_hint}: the riskiest code among the needs (given ones plus those the evidence shows);
	None without input."""
	evidence_needs = [(i, need_from_item(i)) for i in evidence or ()]
	all_needs = list(dict.fromkeys([n for n in needs or () if n in NEEDS] + [n for _, n in evidence_needs if n]))
	if not all_needs:
		return None
	codes = {NEEDS[n] for n in all_needs}
	code = max(codes, key=lambda c: (TIERS.index(default_tier(c)), ORDER[c]))  # highest tier, then table order (R79)
	basis = [f"{n} → {NEEDS[n]}" for n in all_needs]
	basis += [f"{i.get('kind')} {i.get('label')} → {n}" for i, n in evidence_needs if n]
	return {"code": code, "tier": default_tier(code), "size": default_size(code), "basis": basis, "split_hint": len(codes) > 1}
