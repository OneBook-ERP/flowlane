"""Build artefacts tagged with the G-ID (standard §5; Plan 12 Task 3, R105) and the design's customisations they cover.

Convention: a record that has free text carries the gap element ID (`DTC-P2P-R005-G1`) in one of `TAG_FIELDS`; a scan
links it. Records without free text (Property Setter, Custom DocPerm, …), commits and anything else are linked by
hand. Custom-app code is tagged by a comment with the G-ID inside (or just above) the function that holds the item;
files are read as text, never imported. Tag rows are re-derived on each scan; manual rows are kept.

Coverage (R111): every Configured / Custom item of a design step's card (Plan 10 origin classification) is grouped by
the record it comes from (a Client Script's rules and buttons belong to the script). A record no artefact row covers is
*undocumented* — reported as information, never as a fault (standard §8). Site set-up that is not a build — User
Permissions, Accounting Dimensions, Document Naming Rules and fields or setters a settings screen made — is out of scope.
"""

import ast
import os
import re

import frappe

from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import ids
from flowlane.intel.register.requirement import GAP

ARTEFACT = "Intel Build Artefact"
CODE = "Custom App Code"
GAP_TAG = re.compile(r"\b([A-Z][A-Z0-9]{1,7})-([A-Z0-9]{2,5})-R(\d{3,})-G(\d+)\b")
TAG_FIELDS = {
	"Custom Field": ("description",),
	"Client Script": ("name", "script"),
	"Server Script": ("name", "script"),
	"Workflow": ("workflow_name",),
	"Notification": ("name", "subject"),
	"Assignment Rule": ("name", "description"),
	"Print Format": ("name",),
	"Report": ("name",),
	"Webhook": ("name",),
}
TYPES = (
	"Custom Field", "Property Setter", "Custom DocPerm", "Client Script", "Server Script", "Workflow", "Notification", "Assignment Rule",
	"Auto Repeat", "Print Format", "Report", "Webhook", CODE, "Commit", "Other",
)
NOT_BUILT = ("User Permission", "Accounting Dimension", "Naming Rule")  # site set-up, documented in §5 / §6
# the fix type a record of this kind usually is (standard §4): orders link suggestions
KIND_FIX = {
	"Custom Field": "C3", "Property Setter": "C2", "Custom DocPerm": "C1", "Workflow": "C4", "Notification": "C5", "Assignment Rule": "C5",
	"Auto Repeat": "C5", "Print Format": "C6", "Report": "C7", "Client Script": "X1", "Server Script": "X2", "Webhook": "I1", CODE: "X3",
}


def pure_tags(text: str | None) -> list[str]:
	return list(dict.fromkeys(m.group(0) for m in GAP_TAG.finditer(text or "")))


# ---------------------------------------------------------------- the design's customisations


def design_customisations(map: str) -> list[dict]:
	"""Every Configured / Custom item of the design's step DocTypes' cards, deduplicated by (kind, source); each with
	the step DocType it was found on."""
	from flowlane.intel.stepcard import card

	doctypes = []
	for dt in frappe.get_all("Flowlane Map Step", filters={"process_map": map, "erpnext_doctype": ["is", "set"]}, pluck="erpnext_doctype", order_by="sequence asc"):
		if dt not in doctypes and frappe.db.exists("DocType", dt):
			doctypes.append(dt)
	out, seen = [], set()
	for dt in doctypes:
		c = card.get_card(dt)
		workflow = (c["who"]["workflow"] or {}).get("name")
		for item in card.customisations(c):
			key = (item["kind"], _source_key(item.get("source")))
			if key in seen:
				continue
			seen.add(key)
			out.append({**item, "doctype": dt, "workflow": workflow})
	return out


def _source_key(src) -> tuple:
	src = src or {}
	return (src.get("doctype"), src.get("name"), src.get("file"), src.get("note"))


def in_scope(item: dict) -> bool:
	"""A build artefact the register must account for (not site set-up)."""
	if item.get("origin") not in ("Configured", "Custom") or item["kind"] in NOT_BUILT:
		return False
	via = item.get("via")
	if item["kind"] in ("Custom Field", "Property Setter") and via and via not in frappe.get_installed_apps():
		return False  # made by a settings screen (Global Defaults, Print Format "Set as default", …)
	name = (item.get("source") or {}).get("name") or ""
	if item["kind"] == "Custom Field" and name.rpartition("-")[2] in _dimension_fields():
		return False  # an Accounting Dimension's field on a child table: part of that dimension
	return True


def _dimension_fields() -> set:
	if "intel_dimension_fields" not in frappe.local.flags:
		rows = frappe.get_all("Accounting Dimension", pluck="fieldname") if frappe.db.table_exists("Accounting Dimension") else []
		frappe.local.flags.intel_dimension_fields = set(rows)
	return frappe.local.flags.intel_dimension_fields


def item_refs(item: dict) -> list[tuple[str, str]]:
	"""The records an artefact row may name to cover this item; the first is the record it belongs to."""
	src = item.get("source") or {}
	refs = []
	if src.get("doctype") and src.get("name"):
		refs.append((src["doctype"], src["name"]))
	if src.get("file"):
		refs.append((CODE, src["file"]))
	if item["kind"] == "Hook":
		handler = item["label"].split("→")[-1].strip()
		module = handler.rsplit(".", 1)[0]
		refs += [(CODE, f"{module.split('.')[0]}/{module.replace('.', '/')}.py"), (CODE, handler)]
	if item["kind"] == "Custom DocPerm":
		refs.append(("Custom DocPerm", item["doctype"]))
	if item["kind"] == "Custom Field" and item.get("workflow") and src.get("name") == f"{item['doctype']}-workflow_state":
		refs.append(("Workflow", item["workflow"]))  # Frappe made it for the workflow: covered with it
	return refs or [(item["kind"], item.get("label") or item.get("key"))]


def records(items: list[dict]) -> list[dict]:
	"""In-scope items grouped by the record they come from: {ref, refs, kind, label, doctype, origin, items}."""
	out: dict = {}
	for item in items:
		if not in_scope(item):
			continue
		refs = item_refs(item)
		rec = out.setdefault(refs[0], {"ref": refs[0], "refs": set(), "kind": item["kind"], "label": item.get("label"), "doctype": item["doctype"], "origin": item["origin"], "items": []})
		rec["refs"].update(refs)
		rec["items"].append(item.get("label"))
		if item["kind"] == refs[0][0]:  # the record's own item names it best (a Client Script, not one of its rules)
			rec["kind"], rec["label"] = item["kind"], item.get("label")
	return list(out.values())


def covered_refs(map: str) -> set:
	return {(r.ref_doctype, r.ref_name) for r in frappe.get_all(ARTEFACT, filters={"process_map": map}, fields=["ref_doctype", "ref_name"])}


def uncovered(map: str, items: list[dict] | None = None) -> list[dict]:
	covered = covered_refs(map)
	recs = records(design_customisations(map) if items is None else items)
	return [r for r in recs if not (r["refs"] & covered)]


def source_text(rec: dict) -> str:
	doctype, name = rec["ref"]
	return f"{doctype} {name}" if doctype != CODE else name


# ---------------------------------------------------------------- scan and links


def scan(map: str) -> dict:
	"""Link every record that carries one of this design's G-IDs (Tag rows), drop Tag rows no longer found, keep manual
	rows. A tag naming a G-ID that is not in this design is reported, never linked."""
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_company"], as_dict=True)
	prefix = f"{ids.client_code(m.intel_company)}-{m.intel_cycle}-R"
	gaps = {g.gap_id: g.name for g in frappe.get_all(GAP, filters={"process_map": map, "gap_id": ["is", "set"]}, fields=["name", "gap_id"])}
	found: dict = {}  # (gap name, ref_doctype, ref_name) -> artefact_type
	unknown: list[str] = []

	def take(tags, ref_doctype, ref_name, artefact_type):
		for tag in tags:
			if tag in gaps:
				found[(gaps[tag], ref_doctype, ref_name)] = artefact_type
			elif tag not in unknown:
				unknown.append(tag)

	for doctype, fields in TAG_FIELDS.items():
		if not frappe.db.table_exists(doctype):
			continue
		rows = frappe.get_all(doctype, or_filters={f: ["like", f"%{prefix}%"] for f in fields}, fields=["name", *[f for f in fields if f != "name"]])
		for r in rows:
			take(pure_tags(" ".join(str(r.get(f) or "") for f in fields)), doctype, r.name, doctype)
	for path, text in _code_slices(design_customisations(map)):
		take(pure_tags(text), CODE, path, CODE)
	existing = frappe.get_all(ARTEFACT, filters={"process_map": map}, fields=["name", "gap", "ref_doctype", "ref_name", "found_by"])
	have = {(r.gap, r.ref_doctype, r.ref_name): r for r in existing}
	tagged = 0
	with intel_write():
		for (gap, ref_doctype, ref_name), artefact_type in sorted(found.items()):
			if (gap, ref_doctype, ref_name) not in have:
				doc = frappe.get_doc({"doctype": ARTEFACT, "process_map": map, "gap": gap, "artefact_type": artefact_type, "ref_doctype": ref_doctype, "ref_name": ref_name})
				doc.flags.via_scan = True
				doc.insert(ignore_permissions=True)
			tagged += 1
		for key, r in have.items():
			if r.found_by == "Tag" and key not in found:
				frappe.delete_doc(ARTEFACT, r.name, ignore_permissions=True, force=True)
	return {"tagged": tagged, "unknown_ids": sorted(unknown)}


def _code_slices(items: list[dict]) -> list[tuple[str, str]]:
	"""(relative file, text of the function holding the item plus the three lines above it) for custom-app code
	items: the created-by-code lines and the hook handlers."""
	out = []
	for item in items:
		if item.get("origin") != "Custom":
			continue
		src = item.get("source") or {}
		if src.get("file"):
			out += _slice(src["file"], line=src.get("line"))
		elif item["kind"] == "Hook":
			handler = item["label"].split("→")[-1].strip()
			module, _, func = handler.rpartition(".")
			out += _slice(f"{module.split('.')[0]}/{module.replace('.', '/')}.py", func=func)
	return out


def _slice(rel: str, line: int | None = None, func: str | None = None) -> list[tuple[str, str]]:
	app = rel.split("/")[0]
	try:
		path = os.path.join(os.path.dirname(os.path.dirname(frappe.get_app_path(app))), rel)
		with open(path, encoding="utf-8") as f:
			text = f.read()
	except Exception:
		return []
	lines = text.splitlines()
	start, end = (max((line or 1) - 3, 1), (line or 1) + 3) if line else (1, 0)
	try:
		for node in ast.walk(ast.parse(text)):
			if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and ((func and node.name == func) or (line and node.lineno <= line <= (node.end_lineno or node.lineno))):
				start, end = max(node.lineno - 3, 1), node.end_lineno or node.lineno
				break
	except SyntaxError:
		pass
	return [(rel, "\n".join(lines[start - 1 : end]))] if end >= start else []


def link(gap_id: str, artefact_type: str, ref_doctype: str | None = None, ref_name: str | None = None, note: str = "", commit_ref: str = "") -> dict:
	gap = frappe.db.get_value(GAP, {"gap_id": gap_id}, ["name", "process_map"], as_dict=True)
	if not gap:
		frappe.throw(frappe._("Gap element {0} not found").format(gap_id))
	if artefact_type == "Commit":
		ref_doctype, ref_name = "Commit", (commit_ref or ref_name or "").strip()
	doc = frappe.get_doc(
		{"doctype": ARTEFACT, "process_map": gap.process_map, "gap": gap.name, "artefact_type": artefact_type, "ref_doctype": ref_doctype, "ref_name": ref_name, "commit_ref": commit_ref or None, "note": note or None}
	)
	with intel_write():
		doc.insert(ignore_permissions=True)
	return doc.as_dict()


def unlink(name: str) -> None:
	with intel_write():
		frappe.delete_doc(ARTEFACT, name, ignore_permissions=True, force=True)


def validate_artefact(doc) -> None:
	gap = frappe.db.get_value(GAP, doc.gap, ["process_map", "gap_id", "requirement"], as_dict=True)
	if not gap or not gap.gap_id or not gap.requirement:
		frappe.throw(frappe._("{0} is not a gap element of the register").format(doc.gap))
	doc.process_map, doc.gap_id = gap.process_map, gap.gap_id
	if doc.artefact_type not in TYPES:
		frappe.throw(frappe._("Unknown artefact type {0}").format(doc.artefact_type))
	doc.ref_doctype = (doc.ref_doctype or "").strip() or None
	doc.ref_name = (doc.ref_name or "").strip() or None
	if doc.is_new():
		doc.found_by = "Tag" if doc.flags.get("via_scan") else "Manual"
	if doc.artefact_type == "Commit":
		doc.ref_doctype = "Commit"
		doc.ref_name = doc.ref_name or (doc.commit_ref or "").strip() or None
		doc.commit_ref = doc.commit_ref or doc.ref_name
	if not doc.ref_name:
		frappe.throw(frappe._("Name the record, file or commit this artefact is"))
	if doc.ref_doctype and doc.ref_doctype not in TYPES:  # customisation records only: no probing of other DocTypes
		frappe.throw(frappe._("{0} is not a customisation record type").format(doc.ref_doctype))
	if doc.ref_doctype == "Custom DocPerm":
		if not frappe.db.exists("DocType", doc.ref_name):
			frappe.throw(frappe._("Custom DocPerm artefacts name the DocType whose permissions were changed"))
	elif doc.ref_doctype and doc.ref_doctype not in (CODE, "Commit", "Other") and frappe.db.exists("DocType", doc.ref_doctype):
		if not frappe.db.exists(doc.ref_doctype, doc.ref_name):
			frappe.throw(frappe._("{0} {1} does not exist").format(doc.ref_doctype, doc.ref_name))
	if frappe.db.exists(ARTEFACT, {"gap": doc.gap, "ref_doctype": doc.ref_doctype, "ref_name": doc.ref_name, "name": ["!=", doc.name]}):
		frappe.throw(frappe._("{0} is already linked to {1}").format(doc.ref_name, doc.gap_id))


def suggestions(map: str, rec: dict) -> list[dict]:
	"""Live elements of requirements on the record's step DocType, the usual fix type of its kind first."""
	steps = frappe.get_all("Flowlane Map Step", filters={"process_map": map, "erpnext_doctype": rec["doctype"]}, pluck="name")
	rows = frappe.get_all(
		GAP,
		filters={"process_map": map, "requirement": ["is", "set"], "status": ["!=", "Withdrawn"], "map_step": ["in", steps or [""]]},
		fields=["gap_id", "title", "fix_type"],
		order_by="gap_id asc",
	)
	want = KIND_FIX.get(rec["kind"]) or (KIND_FIX[CODE] if rec["ref"][0] == CODE else None)
	return sorted(({"gap_id": r.gap_id, "title": r.title, "fix_type": r.fix_type, "match": r.fix_type == want} for r in rows), key=lambda r: (not r["match"], r["gap_id"]))
