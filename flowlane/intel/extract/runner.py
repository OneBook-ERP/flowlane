"""Extractor run: scanner hits + catalogue -> persistent Intel Transition rows."""

import hashlib
import json

import frappe
from frappe.utils import now_datetime

from flowlane.intel import status
from flowlane.intel.extract.code_edges import add_code_edges, mark_overrides
from flowlane.intel.extract.dashboards import scan_dashboards
from flowlane.intel.extract.hooks import handler_hits, override_hits
from flowlane.intel.extract.scan import ParsedFiles, scan_apps

NEW = "__new__"
PAYMENT_ENTRY = "Payment Entry"
# Payment Reference child table -> the documents it may reference. Payment Entry: payment_entry.get_valid_reference_doctypes
# plus the HRMS employee payments (hrms.overrides.employee_payment_entry). Journal Entry Account: only the HRMS references
# (payroll accrual / bank entry, advance return, claim paid by journal), so ERPNext's own journal references stay unmapped.
PAYMENT_REF_TARGETS = {
	"Payment Entry Reference": {
		"Sales Order",
		"Sales Invoice",
		"Purchase Order",
		"Purchase Invoice",
		"Journal Entry",
		"Dunning",
		"Expense Claim",
		"Employee Advance",
	},
	"Journal Entry Account": {"Payroll Entry", "Employee Advance", "Expense Claim"},
}
COPY_FIELDS = (
	"from_doctype",
	"to_doctype",
	"kind",
	"method",
	"app",
	"source_file",
	"source_line",
	"link_child_doctype",
	"link_field",
	"requires_submitted",
	"partial_allowed",
	"condition_text",
	"is_dynamic",
	"is_custom_app",
	"inferred_via",
	"overridden_by",
)


def fingerprint(from_doctype: str, to_doctype: str, kind: str, method: str) -> str:
	return hashlib.sha1("|".join((from_doctype, to_doctype, kind, method)).encode()).hexdigest()


def run_extraction() -> str:
	run = frappe.get_doc(
		{"doctype": "Intel Extractor Run", "started_on": now_datetime(), "status": "Running"}
	).insert(ignore_permissions=True)
	savepoint = "intel_extract"
	frappe.db.savepoint(savepoint)
	try:
		_extract(run)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.db.set_value(
			"Intel Extractor Run",
			run.name,
			{"status": "Failed", "finished_on": now_datetime(), "error": frappe.get_traceback()},
		)
		if not frappe.flags.in_test:
			frappe.db.commit()
		raise
	return run.name


def _extract(run) -> None:
	seen: dict[str, dict] = {}
	apps = frappe.get_installed_apps()
	files = ParsedFiles()
	# hook handlers and override classes first: their `via` wins over a plain scan of the same line
	code_hits = handler_hits(files) + override_hits(files)
	mapper_hits, file_hits = scan_apps(apps, files)
	for app, hit in mapper_hits:
		_add_hit(seen, app, hit)
	members = _cycle_members()
	_add_new_transitions(seen, members)
	_add_link_specs(seen, members)
	_add_status_logs(seen, members)
	_add_dashboards(seen, [m["name"] for m in members])
	_fill_missing_links(seen)
	add_code_edges(seen, _put, code_hits + file_hits)
	mark_overrides(seen)
	diff = _upsert(seen, run.name)
	run.db_set(
		{
			"status": "Done",
			"finished_on": now_datetime(),
			"apps_scanned": json.dumps(apps),
			"counts": json.dumps(_counts(seen)),
			"diff_summary": json.dumps(diff),
		}
	)


def _fill_missing_links(seen: dict) -> None:
	"""Mapper transitions whose link field the scanner could not read: look for a Link field on the
	child (or the target's item table) that points back at the source doctype."""
	for row in seen.values():
		if row["kind"] != "Mapper" or row.get("is_dynamic") or row.get("link_field"):
			continue
		found = _find_back_link(row["from_doctype"], row["to_doctype"], row.get("link_child_doctype"))
		if found:
			row["link_child_doctype"], row["link_field"] = found


def _find_back_link(from_doctype: str, to_doctype: str, child: str | None) -> tuple[str, str] | None:
	candidates = [child] if child else _child_tables(to_doctype)
	for dt in candidates:
		if not dt or not frappe.db.exists("DocType", dt):
			continue
		for field in frappe.get_meta(dt).get_link_fields():
			if field.options == from_doctype:
				return dt, field.fieldname
	return None


def _child_tables(doctype: str) -> list[str]:
	if not frappe.db.exists("DocType", doctype):
		return []
	meta = frappe.get_meta(doctype)
	tables = [f for f in meta.get_table_fields()]
	items = [f for f in tables if f.fieldname == "items"]
	return [f.options for f in items or tables]


def _put(seen: dict, **row) -> None:
	fp = fingerprint(row["from_doctype"], row["to_doctype"], row["kind"], row["method"])
	seen.setdefault(fp, {"fingerprint": fp, "active": 1, "is_custom_app": 0, "inferred_via": None, "overridden_by": None, **row})


def _add_hit(seen: dict, app: str, hit) -> None:
	dynamic = bool(hit.is_dynamic)
	frm, to = hit.from_doctype or "?", hit.to_doctype or "?"
	method = hit.method
	if dynamic:
		frm, to, method = "?", "?", f"{hit.method}:{hit.source_line}"
	_put(
		seen,
		from_doctype=frm,
		to_doctype=to,
		kind="Mapper",
		method=method,
		app=app,
		source_file=hit.source_file,
		source_line=hit.source_line,
		link_child_doctype=hit.link_child_doctype,
		link_field=hit.link_field,
		requires_submitted=int(hit.requires_submitted),
		partial_allowed=int(hit.partial_allowed),
		condition_text=_condition(hit),
		is_dynamic=int(dynamic),
	)


def _condition(hit) -> str:
	if "subcontracting_receipt" in hit.method:
		return f"{hit.condition_text} (via Subcontracting Receipt)".strip()
	return hit.condition_text


def _cycle_members() -> list[dict]:
	"""Distinct member doctypes that exist on this site, with their cycles and traits."""
	found: dict[str, dict] = {}
	for cycle in frappe.get_all("Intel Cycle", pluck="name"):
		for row in frappe.get_doc("Intel Cycle", cycle).members:
			dt = row.member_doctype
			if not dt or not frappe.db.exists("DocType", dt):
				continue
			if dt not in found:
				meta = frappe.get_meta(dt)
				found[dt] = {
					"name": dt,
					"cycles": set(),
					"submittable": bool(meta.is_submittable),
					"standalone": not (meta.istable or meta.issingle),
				}
			found[dt]["cycles"].add(cycle)
	return list(found.values())


def _add_dashboards(seen: dict, doctypes: list[str]) -> None:
	# a dashboard also lists upstream documents, so a mapper/link spec in either direction wins
	known = {(r["from_doctype"], r["to_doctype"]) for r in seen.values() if r["kind"] != "Manual"}
	for frm, to, fieldname in scan_dashboards(doctypes):
		if (frm, to) in known or (to, frm) in known:
			continue
		_put(
			seen,
			from_doctype=frm,
			to_doctype=to,
			kind="Dashboard",
			method=f"dashboard:{fieldname}",
			link_field=fieldname,
		)


def _add_new_transitions(seen: dict, members: list[dict]) -> None:
	for member in members:
		if member["standalone"]:
			_put(
				seen,
				from_doctype=NEW,
				to_doctype=member["name"],
				kind="Manual",
				method="manual:new",
			)


def _add_link_specs(seen: dict, members: list[dict]) -> None:
	for spec in frappe.get_all(
		"Intel Link Spec",
		fields=["child_doctype", "doctype_field", "name_field", "kind", "cycle", "source_doctype", "target_doctype"],
	):
		method = f"linkspec:{spec.kind}:{spec.child_doctype}.{spec.name_field}"
		if not _exists(spec.child_doctype):
			continue  # its app is not installed on this site
		if spec.kind == "Payment Reference":
			payment = spec.target_doctype or PAYMENT_ENTRY  # the document that carries the reference rows
			allowed = PAYMENT_REF_TARGETS.get(spec.child_doctype, set())
			targets = [
				m["name"]
				for m in members
				if m["submittable"]
				and m["name"] in allowed
				and m["name"] != payment
				and (not spec.cycle or spec.cycle in m["cycles"])
			]
			for dt in targets:
				_put(
					seen,
					from_doctype=dt,
					to_doctype=payment,
					kind="Payment Reference",
					method=method,
					link_child_doctype=spec.child_doctype,
					link_field=spec.name_field,
					# the miner filters child rows on <doctype_field> = from_doctype
					condition_text=f"doctype_field={spec.doctype_field}" if spec.doctype_field else "",
				)
		elif spec.kind == "Header Link":
			_add_header_link(seen, spec, method)
		elif spec.kind in ("Return", "Amend"):
			dt = spec.child_doctype
			_put(
				seen,
				from_doctype=dt,
				to_doctype=dt,
				kind=spec.kind,
				method=method,
				link_child_doctype=spec.child_doctype,
				link_field=spec.name_field,
			)


def _add_status_logs(seen: dict, members: list[dict]) -> None:
	"""One Status Change transition per member DocType with a status log spec (E3). Not a link kind: never mined."""
	names = {m["name"] for m in members}
	for row in status.specs():
		if row["doctype"] in names:
			_put(
				seen,
				from_doctype=row["doctype"],
				to_doctype=row["doctype"],
				kind=status.KIND,
				method=f"statuslog:{row['log_table']}",
				link_child_doctype=row["log_table"],
				link_field=row["to_field"],
			)


def _add_header_link(seen: dict, spec, method: str) -> None:
	"""`<child_doctype>.<name_field>` (a header field, or a child column when target_doctype is set) on target points at source."""
	target = spec.target_doctype or spec.child_doctype
	if not spec.source_doctype or not (_exists(spec.source_doctype) and _exists(target)):
		return
	_put(
		seen,
		from_doctype=spec.source_doctype,
		to_doctype=target,
		kind="Header Link",
		method=f"{method}->{target}",
		link_child_doctype=spec.child_doctype,
		link_field=spec.name_field,
		# optional discriminator column (Dynamic Link reference_type): the miner filters on <doctype_field> = from_doctype
		condition_text=f"doctype_field={spec.doctype_field}" if spec.doctype_field else "",
	)


def _exists(doctype: str | None) -> bool:
	return bool(doctype) and bool(frappe.db.exists("DocType", doctype))


def _norm(value):
	return value or None


def _upsert(seen: dict, run_name: str) -> dict:
	diff = {"added": [], "removed": [], "changed": []}
	existing = {r.name: r for r in frappe.get_all("Intel Transition", fields=["name", "active", *COPY_FIELDS])}
	for fp, row in seen.items():
		old = existing.get(fp)
		values = {k: row.get(k) for k in COPY_FIELDS if k in row}
		if old is None:
			frappe.get_doc(
				{"doctype": "Intel Transition", "fingerprint": fp, "active": 1, "last_run": run_name, **values}
			).insert(ignore_permissions=True)
			diff["added"].append(fp)
			continue
		changes = {k: v for k, v in values.items() if _norm(old.get(k)) != _norm(v)}
		if not old.active:
			changes["active"] = 1
		if changes:
			diff["changed"].append(fp)
		frappe.db.set_value("Intel Transition", fp, {**changes, "last_run": run_name})
	for fp, old in existing.items():
		if fp not in seen and old.active:
			frappe.db.set_value("Intel Transition", fp, "active", 0)
			diff["removed"].append(fp)
	return diff


def _counts(seen: dict) -> dict:
	counts = {"total": len(seen), "dynamic": sum(1 for r in seen.values() if r.get("is_dynamic"))}
	for row in seen.values():
		counts[row["kind"]] = counts.get(row["kind"], 0) + 1
	return counts


def print_cycle_edges(cycle: str) -> None:
	"""Print active transitions touching a cycle's members (checkpoint helper)."""
	members = [r.member_doctype for r in frappe.get_doc("Intel Cycle", cycle).members]
	rows = frappe.get_all(
		"Intel Transition",
		filters={"active": 1, "from_doctype": ["in", members + [NEW]], "to_doctype": ["in", members]},
		fields=["from_doctype", "to_doctype", "kind", "link_child_doctype", "link_field", "method"],
		order_by="kind, from_doctype, to_doctype",
	)
	for r in rows:
		link = f"{r.link_child_doctype}.{r.link_field}" if r.link_child_doctype else (r.link_field or "-")
		print(f"{r.from_doctype} → {r.to_doctype}  {r.kind}  {link}  {r.method}")
