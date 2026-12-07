"""Catalog step codes `<CYCLE>.<subprocess>.<step>` (standard §5, R68).

A subprocess is a business document: subprocess numbers follow the first appearance of each member DocType in the cycle's
member order. Within it, `.01` is the plain node, then sub-type nodes in member-row order, then status nodes in status
position order. Codes are drafted once (`draft_step_codes`), committed to `catalog/seed/step_codes.json` and seeded
append-only: an existing code never moves, a removed node is retired (its code never reused), a new node takes the next
free number. A node the seed does not know (custom-app member, site-only status or sub-type) gets `<ss>.9n` and
`client_specific`; a manual design step gets `<CYCLE>.99.<nn>`, stored on the map step only.
"""

import json
from pathlib import Path

import frappe

from flowlane.intel import nodes

CATALOG_STEP = "Intel Catalog Step"
MAP_STEP = "Flowlane Map Step"
SEED_FILE = Path(__file__).resolve().parent.parent / "catalog" / "seed" / "step_codes.json"
CLIENT_FROM = 91  # client-specific numbers: .91, .92, … (and subprocess 91+ for a DocType the seed does not know)
MANUAL_SUBPROCESS = "99"
START_CODE = "00.00"  # the design's Start pseudo-step


def _two(n: int) -> str:
	return f"{n:02d}"


def _values(row: dict) -> list[str]:
	return [v.strip() for v in (row.get("discriminator_values") or "").splitlines() if v.strip()]


def _doctype_nodes(doctype: str, rows: list[dict], status_values: dict) -> list[str]:
	"""Nodes of one DocType in code order: plain node, sub-types in member-row order, statuses in position order."""
	plain = [doctype] if any(not _values(r) and not r.get("status_flow") for r in rows) else []
	subtypes = [nodes.node_id(doctype, v) for r in rows if not r.get("status_flow") for v in _values(r)]
	statuses = [
		nodes.node_id(doctype, v)
		for r in rows
		if r.get("status_flow")
		for v in (_values(r) or status_values.get(doctype, []))
	]
	return list(dict.fromkeys(plain + subtypes + statuses))


def draft_step_codes(cycle: str, members: list[dict], status_values: dict[str, list[str]], existing: list[dict] | None = None) -> list[dict]:
	"""Pure. `members`: the cycle's member rows in `idx` order ({member_doctype, discriminator_values, status_flow});
	`status_values`: DocType -> status names in position order; `existing`: the committed rows of this cycle (codes kept,
	missing nodes retired, new nodes appended). Client-specific rows are never part of the seed."""
	by_doctype: dict[str, list[dict]] = {}
	for row in members:
		by_doctype.setdefault(row["member_doctype"], []).append(row)
	old = [dict(r) for r in existing or [] if not r.get("client_specific")]
	old_by_node = {r["node"]: r for r in old}
	subprocess_of = {r["subprocess_title"]: r["subprocess_code"] for r in old}
	used_sub = {int(c.split(".")[1]) for c in subprocess_of.values()}
	out, wanted = [], set()
	for doctype, rows in by_doctype.items():
		sub = subprocess_of.get(doctype)
		if not sub:
			n = max([u for u in used_sub if u < CLIENT_FROM] or [0]) + 1
			used_sub.add(n)
			sub = subprocess_of[doctype] = f"{cycle}.{_two(n)}"
		used_steps = {int(r["step_code"].rsplit(".", 1)[1]) for r in old if r["subprocess_code"] == sub}
		for node in _doctype_nodes(doctype, rows, status_values):
			wanted.add(node)
			if node in old_by_node:
				out.append({**old_by_node[node], "retired": 0})
				continue
			n = max([u for u in used_steps if u < CLIENT_FROM] or [0]) + 1
			used_steps.add(n)
			out.append(_row(cycle, f"{sub}.{_two(n)}", sub, doctype, node))
	out += [{**r, "retired": 1} for r in old if r["node"] not in wanted]
	return sorted(out, key=lambda r: r["step_code"])


def _row(cycle: str, code: str, sub: str, doctype: str, node: str, client_specific: int = 0) -> dict:
	return {
		"cycle": cycle,
		"step_code": code,
		"subprocess_code": sub,
		"subprocess_title": doctype,
		"node": node,
		"title": nodes.label(node),
		"client_specific": client_specific,
		"retired": 0,
	}


# ---------------------------------------------------------------- seed (maintainers redraft; migrate loads append-only)


def cycle_members(cycle_rows: dict) -> list[dict]:
	return [
		{k: m.get(k) for k in ("member_doctype", "discriminator_values", "status_flow")} for m in cycle_rows.get("members", [])
	]


def redraft_seed() -> list[dict]:
	"""Maintainer helper: redraft step_codes.json from cycles.json and this site's status records, keeping every committed
	code (append-only). Write the result with `write_seed`."""
	from flowlane.intel import status

	cycles = json.loads((SEED_FILE.parent / "cycles.json").read_text())
	committed = json.loads(SEED_FILE.read_text()) if SEED_FILE.exists() else []
	out = []
	for c in cycles:
		members = cycle_members(c)
		statuses = {m["member_doctype"]: [s.name for s in status.statuses(m["member_doctype"])] for m in members if m.get("status_flow")}
		out += draft_step_codes(c["cycle_name"], members, statuses, [r for r in committed if r["cycle"] == c["cycle_name"]])
	return out


def write_seed(rows: list[dict]) -> None:
	SEED_FILE.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")


def load_seed() -> int:
	"""Upsert the committed codes (append-only): never deletes, never renumbers; client-specific rows are left alone."""
	if not SEED_FILE.exists() or not frappe.db.table_exists(CATALOG_STEP):
		return 0
	count = 0
	for row in json.loads(SEED_FILE.read_text()):
		name = frappe.db.exists(CATALOG_STEP, row["step_code"])
		if name:
			doc = frappe.get_doc(CATALOG_STEP, name)
			if doc.client_specific:
				continue
			doc.update(row)
			doc.flags.ignore_links = True
			doc.save(ignore_permissions=True)
		else:
			doc = frappe.get_doc({"doctype": CATALOG_STEP, **row})
			doc.flags.ignore_links = True
			doc.insert(ignore_permissions=True)
		count += 1
	return count


# ---------------------------------------------------------------- lookup


def step_code(cycle: str, node: str) -> str | None:
	"""The node's live (not retired) catalog code, seeded or client-specific."""
	return frappe.db.get_value(CATALOG_STEP, {"cycle": cycle, "node": node, "retired": 0}, "step_code")


def ensure_step_code(cycle: str, node: str) -> str:
	"""step_code, else a new client-specific code: `<ss>.9n` in the DocType's subprocess, or a new subprocess from 91 for a
	DocType the catalog does not know."""
	found = step_code(cycle, node)
	if found:
		return found
	doctype, _ = nodes.split(node)
	rows = frappe.get_all(CATALOG_STEP, filters={"cycle": cycle}, fields=["step_code", "subprocess_code", "subprocess_title"])
	sub = next((r.subprocess_code for r in rows if r.subprocess_title == doctype), None)
	if not sub:
		used = {int(r.subprocess_code.split(".")[1]) for r in rows}
		sub = f"{cycle}.{_two(_next_client(used))}"
	used_steps = {int(r.step_code.rsplit(".", 1)[1]) for r in rows if r.subprocess_code == sub}
	code = f"{sub}.{_two(_next_client(used_steps))}"
	doc = frappe.get_doc({"doctype": CATALOG_STEP, **_row(cycle, code, sub, doctype, node, client_specific=1)})
	doc.flags.ignore_links = True
	doc.insert(ignore_permissions=True)
	return code


def _next_client(used: set) -> int:
	n = CLIENT_FROM
	while n in used:
		n += 1
	return n


def assign_design_codes(map: str) -> int:
	"""Set `intel_step_code` on every step of a design that has none (idempotent): Start `<CYCLE>.00.00`, catalog nodes
	from the catalog, manual steps `<CYCLE>.99.<nn>` in sequence order. Returns the number of steps coded."""
	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	if not cycle:
		return 0
	steps = frappe.get_all(
		MAP_STEP,
		filters={"process_map": map},
		fields=["name", "step_id", "erpnext_doctype", "intel_state", "intel_step_code"],
		order_by="sequence asc, creation asc",
	)
	manual_used = {
		int(s.intel_step_code.rsplit(".", 1)[1]) for s in steps if (s.intel_step_code or "").startswith(f"{cycle}.{MANUAL_SUBPROCESS}.")
	}
	done = 0
	for s in steps:
		if s.intel_step_code:
			continue
		if s.step_id == "START":
			code = f"{cycle}.{START_CODE}"
		elif s.intel_state == "Manual" or not s.erpnext_doctype:
			n = max(manual_used or {0}) + 1
			manual_used.add(n)
			code = f"{cycle}.{MANUAL_SUBPROCESS}.{_two(n)}"
		else:
			code = ensure_step_code(cycle, s.step_id)
		frappe.db.set_value(MAP_STEP, s.name, "intel_step_code", code, update_modified=False)
		done += 1
	return done
