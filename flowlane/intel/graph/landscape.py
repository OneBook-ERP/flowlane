"""Whole-ERP landscape: modules as zones (used or installed-unused), key DocTypes, cross-module hand-offs.

A module is "used" when any tracked DocType in it holds documents. Tracked DocTypes are the submittable
(transaction) ones plus every DocType that is an endpoint of an active transition; counting every master and
setting would be slow and says little about use.
"""

import frappe

CACHE_KEY = "flowlane_intel_landscape_counts"
CACHE_TTL = 3600
TOP_DOCTYPES = 8
NEW = "__new__"
HANDOFF_KINDS = ["Mapper", "Payment Reference"]

# Framework, admin and Flowlane's own modules are not part of the business landscape.
EXCLUDED_MODULES = {
	"Core", "Desk", "Custom", "Email", "Website", "Printing", "Workflow", "Integrations", "Automation",
	"Contacts", "Geo", "Social", "Data Migration", "Utilities", "Setup", "Portal", "Regional",
	"Communication", "EDI", "Telephony", "Bulk Transaction", "Search", "Event Streaming", "Offline",
	"Flowlane", "Flowlane Intel", "Flowlane Gov", "Flowlane Process", "Flowlane Lane",
}
EXCLUDED_APPS = {"frappe", "flowlane"}
EXCLUDED_PREFIXES = ("Flowlane",)
# Background / system submittables that are not user-facing business documents.
EXCLUDED_DOCTYPES = {"Ledger Merge", "Bulk Transaction Log", "Serial and Batch Bundle"}
EXCLUDED_DOCTYPE_PREFIXES = ("Repost ", "Process ")


def build_landscape() -> dict:
	modules = _module_defs()
	doctypes = _doctypes_by_module(set(modules))
	transitions = _transitions()
	key = _key_doctypes(transitions)
	doctype_module = {d["name"]: d["module"] for ds in doctypes.values() for d in ds}
	tracked = {d["name"] for ds in doctypes.values() for d in ds if d["is_transaction"]}
	tracked |= {t.from_doctype for t in transitions} | {t.to_doctype for t in transitions}
	counts = _counts(sorted(n for n in tracked if n in doctype_module))
	return {
		"modules": [_module(m, modules[m], doctypes.get(m, []), counts, key) for m in sorted(modules)],
		"handoffs": _handoffs(transitions, doctype_module, counts),
		"cycles": _cycles(doctype_module),
		"apps": sorted({a for a in modules.values()}),
	}


def _is_background(name: str) -> bool:
	return name in EXCLUDED_DOCTYPES or name.startswith(EXCLUDED_DOCTYPE_PREFIXES)


def _key_doctypes(transitions: list) -> set[str]:
	"""Transition endpoints and cycle members: ranked ahead of other DocTypes within a module."""
	members = frappe.get_all("Intel Cycle Member", pluck="member_doctype", limit_page_length=0)
	return set(members) | {t.from_doctype for t in transitions} | {t.to_doctype for t in transitions}


def _module_defs() -> dict[str, str]:
	installed = set(frappe.get_installed_apps()) - EXCLUDED_APPS
	rows = frappe.get_all("Module Def", fields=["name", "app_name"], limit_page_length=0)
	return {
		r.name: r.app_name
		for r in rows
		if r.app_name in installed and r.name not in EXCLUDED_MODULES and not r.name.startswith(EXCLUDED_PREFIXES)
	}


def _doctypes_by_module(modules: set[str]) -> dict[str, list[dict]]:
	rows = frappe.get_all(
		"DocType",
		filters={"module": ["in", list(modules)], "istable": 0, "issingle": 0, "is_virtual": 0},  # a virtual DocType has no table to count
		fields=["name", "module", "is_submittable"],
		limit_page_length=0,
	)
	out: dict[str, list[dict]] = {}
	for r in rows:
		if _is_background(r.name):
			continue
		out.setdefault(r.module, []).append(
			{"name": r.name, "module": r.module, "is_transaction": bool(r.is_submittable)}
		)
	return out


def _transitions() -> list:
	return frappe.get_all(
		"Intel Transition",
		filters={"active": 1, "kind": ["in", HANDOFF_KINDS]},
		fields=["fingerprint", "from_doctype", "to_doctype", "kind"],
		limit_page_length=0,
	)


def _counts(names: list[str]) -> dict[str, int]:
	cache = frappe.cache
	key = f"{CACHE_KEY}:{frappe.local.site}"
	cached = cache.get_value(key) or {}
	missing = [n for n in names if n not in cached]
	if missing:
		for n in missing:
			cached[n] = frappe.db.count(n)
		cache.set_value(key, cached, expires_in_sec=CACHE_TTL)
	return {n: cached[n] for n in names}


def _module(name: str, app: str, doctypes: list[dict], counts: dict, key: set) -> dict:
	tracked = [
		{"name": d["name"], "is_transaction": d["is_transaction"], "doc_count": counts[d["name"]]}
		for d in doctypes
		if d["name"] in counts
	]
	tracked.sort(key=lambda d: (d["name"] not in key, -d["doc_count"], not d["is_transaction"], d["name"]))
	total = sum(d["doc_count"] for d in tracked)
	shown = [{**d, "used": d["doc_count"] > 0} for d in tracked[:TOP_DOCTYPES]]
	return {
		"name": name,
		"app": app,
		"used": total > 0,
		"doc_count": total,
		"doctypes": shown,
		"more_doctypes": max(len(tracked) - TOP_DOCTYPES, 0),
	}


def _handoffs(transitions: list, doctype_module: dict, counts: dict) -> list[dict]:
	groups: dict[tuple, dict] = {}
	for t in transitions:
		src, dst = doctype_module.get(t.from_doctype), doctype_module.get(t.to_doctype)
		if not src or not dst or src == dst:
			continue
		g = groups.setdefault((src, dst), {"pairs": {}, "fingerprints": []})
		g["fingerprints"].append(t.fingerprint)
		g["pairs"].setdefault((t.from_doctype, t.to_doctype), 0)
		g["pairs"][(t.from_doctype, t.to_doctype)] += counts.get(t.from_doctype, 0)
	return [_handoff(k, g, counts) for k, g in sorted(groups.items())]


def _handoff(key: tuple, group: dict, counts: dict) -> dict:
	top = sorted(group["pairs"], key=lambda p: (-counts.get(p[0], 0), p))[:2]
	return {
		"from_module": key[0],
		"to_module": key[1],
		"label": ", ".join(f"{a} → {b}" for a, b in top),
		"transitions": group["fingerprints"],
		"used": any(counts.get(a, 0) > 0 for a, _ in group["pairs"]),
	}


def _cycles(doctype_module: dict) -> list[dict]:
	rows = frappe.get_all(
		"Intel Cycle Member", fields=["parent", "member_doctype"], order_by="parent asc, idx asc", limit_page_length=0
	)
	cycles: dict[str, list[str]] = {}
	for r in rows:
		module = doctype_module.get(r.member_doctype)
		mods = cycles.setdefault(r.parent, [])
		if module and module not in mods:
			mods.append(module)
	return [{"name": n, "modules": m} for n, m in cycles.items()]
