"""Site configuration attached to a step, read from the database: permissions, workflow, notifications, assignment
rules, auto repeat, naming, print formats, user-permission restricted fields, webhooks, accounting dimensions.

Disabled notifications, assignment rules and webhooks are listed and flagged, as Server Scripts are (R65)."""

from urllib.parse import urlparse

import frappe

from flowlane.intel.graph import site_config
from flowlane.intel.stepcard import origin
from flowlane.intel.stepcard.origin import CONFIGURED, STANDARD, compact

RIGHTS = ("read", "write", "create", "submit", "cancel", "amend", "delete")


def perms(doctype: str) -> dict:
	"""Permission rows in force (Custom DocPerm replaces DocPerm when the site customised them)."""
	custom = bool(frappe.db.exists("Custom DocPerm", {"parent": doctype}))
	rows = [
		compact(
			{
				"role": r.role,
				"permlevel": r.permlevel,
				"rights": [right for right in RIGHTS if r.get(right)],
				"if_owner": r.if_owner,
				"origin": CONFIGURED if custom else STANDARD,
			}
		)
		for r in frappe.get_meta(doctype).permissions
	]
	return {"custom": custom, "rows": sorted(rows, key=lambda r: (r.get("permlevel", 0), r["role"]))}


def workflow(doctype: str) -> dict | None:
	flows = site_config.workflows_for(doctype)
	if not flows:
		return None
	flow = flows[0]
	modified = frappe.db.get_value("Workflow", flow["name"], "modified")
	return {
		"key": f"workflow:{flow['name']}",
		**flow,
		"origin": CONFIGURED,
		"source": origin.record_source("Workflow", flow["name"], modified),
	}


def notifications(doctype: str) -> list[dict]:
	rows = frappe.get_all(
		"Notification",
		filters={"document_type": doctype},
		fields=[
			"enabled", "name", "event", "method", "value_changed", "date_changed", "days_in_advance", "condition", "channel",
			"subject", "is_standard", "module", "modified", "send_to_all_assignees",
		],
		order_by="name asc",
	)
	recipients = _children("Notification Recipient", "Notification", [r.name for r in rows], ["receiver_by_role", "receiver_by_document_field", "cc", "condition"])
	return [
		compact(
			{
				"key": f"notification:{r.name}",
				"name": r.name,
				"event": _event_text(r),
				"condition": r.condition,
				"channel": r.channel,
				"subject": r.subject,
				"recipients": _recipients(recipients.get(r.name, []), r.send_to_all_assignees),
				"disabled": not r.enabled,
				"origin": origin.record_tag(r.module, bool(r.is_standard)),
				"source": origin.record_source("Notification", r.name, r.modified),
			}
		)
		for r in rows
	]


def _event_text(r) -> str:
	if r.event == "Method":
		return f"Method {r.method}"
	if r.event == "Value Change":
		return f"Value Change of {r.value_changed}"
	if r.event in ("Days Before", "Days After"):
		return f"{r.days_in_advance} {r.event} {r.date_changed}"
	return r.event or ""


def _recipients(rows: list, all_assignees) -> list[str]:
	out = []
	for r in rows:
		who = (
			f"role {r.receiver_by_role}"
			if r.receiver_by_role
			else f"field {r.receiver_by_document_field}"
			if r.receiver_by_document_field
			else None
		)
		if r.cc:
			n = len([x for x in r.cc.replace(",", "\n").splitlines() if x.strip()])
			who = f"{who} + {n} cc" if who else f"{n} cc address(es)"
		if who:
			out.append(f"{who} (if {r.condition})" if r.condition else who)
	if all_assignees:
		out.append("all assignees")
	return out


def assignment_rules(doctype: str) -> list[dict]:
	rows = frappe.get_all(
		"Assignment Rule",
		filters={"document_type": doctype},
		fields=["name", "disabled", "rule", "priority", "assign_condition", "unassign_condition", "close_condition", "field", "modified"],
		order_by="priority desc, name asc",
	)
	users = _children("Assignment Rule User", "Assignment Rule", [r.name for r in rows], ["user"])
	return [
		compact(
			{
				"key": f"assignment:{r.name}",
				"name": r.name,
				"rule": f"{r.rule} ({r.field})" if r.rule == "Based on Field" and r.field else r.rule,
				"condition": r.assign_condition,
				"unassign_condition": r.unassign_condition,
				"close_condition": r.close_condition,
				"users": [u.user for u in users.get(r.name, [])],
				"disabled": r.disabled,
				"origin": CONFIGURED,
				"source": origin.record_source("Assignment Rule", r.name, r.modified),
			}
		)
		for r in rows
	]


def auto_repeat(doctype: str, changes: list[dict]) -> dict | None:
	meta = frappe.get_meta(doctype)
	if not meta.allow_auto_repeat:
		return None
	changed = next((c for c in changes if c["property"] == "allow_auto_repeat"), None)
	return compact(
		{
			"key": f"auto_repeat:{doctype}",
			"active": frappe.db.count("Auto Repeat", {"reference_doctype": doctype, "disabled": 0, "status": "Active"}),
			"origin": changed["origin"] if changed else STANDARD,
			"source": changed["source"] if changed else None,
		}
	)


def naming(doctype: str, changes: list[dict]) -> dict:
	meta = frappe.get_meta(doctype)
	series = meta.get_field("naming_series")
	changed = next((c for c in changes if c["property"] == "autoname"), None)
	rules = frappe.get_all(
		"Document Naming Rule",
		filters={"document_type": doctype, "disabled": 0},
		fields=["name", "prefix", "prefix_digits", "priority", "modified"],
		order_by="priority desc",
	)
	return compact(
		{
			"autoname": meta.autoname,
			"autoname_origin": changed["origin"] if changed else STANDARD,
			"series": [s for s in (series.options or "").splitlines() if s.strip()] if series else [],
			"rules": [
				{
					"key": f"naming_rule:{r.name}",
					"prefix": r.prefix,
					"digits": r.prefix_digits,
					"origin": CONFIGURED,
					"source": origin.record_source("Document Naming Rule", r.name, r.modified),
				}
				for r in rules
			],
		}
	)


def print_formats(doctype: str) -> list[dict]:
	default = frappe.get_meta(doctype).default_print_format
	rows = frappe.get_all(
		"Print Format",
		filters={"doc_type": doctype},
		fields=["name", "standard", "print_format_type", "disabled", "module", "modified", "custom_format"],
		order_by="name asc",
	)
	return [
		compact(
			{
				"key": f"print:{r.name}",
				"name": r.name,
				"type": r.print_format_type,
				"default": r.name == default,
				"disabled": r.disabled,
				"origin": origin.record_tag(r.module, r.standard == "Yes"),
				"source": origin.record_source("Print Format", r.name, r.modified),
			}
		)
		for r in rows
	]


def user_permission_fields(doctype: str) -> list[dict]:
	"""Header Link fields whose target DocType has User Permissions on this site (and that do not ignore them). Which
	fields are restricted is design; how many users hold a permission is data and is not read (R59a)."""
	allowed = set(frappe.get_all("User Permission", fields=["allow"], group_by="allow", pluck="allow"))
	out = []
	for df in frappe.get_meta(doctype).get_link_fields():
		if df.options in allowed and not df.ignore_user_permissions:
			out.append(
				{
					"key": f"user_permission:{doctype}.{df.fieldname}",
					"fieldname": df.fieldname,
					"label": df.label,
					"target": df.options,
					"origin": CONFIGURED,
					"source": {"doctype": "User Permission", "name": f"allow = {df.options}"},
				}
			)
	return out


def webhooks(doctype: str) -> list[dict]:
	rows = frappe.get_all(
		"Webhook",
		filters={"webhook_doctype": doctype},
		fields=["name", "enabled", "webhook_docevent", "condition", "request_url", "request_method", "modified"],
		order_by="name asc",
	)
	return [
		compact(
			{
				"key": f"webhook:{r.name}",
				"name": r.name,
				"event": r.webhook_docevent,
				"condition": r.condition,
				"target": f"{r.request_method or 'POST'} {_host(r.request_url)}",
				"disabled": not r.enabled,
				"origin": CONFIGURED,
				"source": origin.record_source("Webhook", r.name, r.modified),
			}
		)
		for r in rows
	]


def _host(url: str | None) -> str:
	"""Host only: paths and query strings of webhook URLs often carry tokens (R63)."""
	parsed = urlparse((url or "").strip())
	return parsed.netloc or "(dynamic or invalid URL)"


def dimensions(doctype: str) -> list[dict]:
	if not frappe.db.exists("DocType", "Accounting Dimension"):
		return []
	meta = frappe.get_meta(doctype)
	rows = [
		r
		for r in frappe.get_all(
			"Accounting Dimension", filters={"disabled": 0}, fields=["name", "fieldname", "document_type", "modified"], order_by="name asc"
		)
		if meta.has_field(r.fieldname)
	]
	details = _children(
		"Accounting Dimension Detail", "Accounting Dimension", [r.name for r in rows], ["company", "mandatory_for_bs", "mandatory_for_pl"]
	)
	return [
		compact(
			{
				"key": f"dimension:{r.name}",
				"name": r.name,
				"fieldname": r.fieldname,
				"mandatory_for": [
					f"{d.company}: {', '.join(x for x, on in (('balance sheet', d.mandatory_for_bs), ('profit and loss', d.mandatory_for_pl)) if on)}"
					for d in details.get(r.name, [])
					if d.mandatory_for_bs or d.mandatory_for_pl
				],
				"origin": CONFIGURED,
				"source": origin.record_source("Accounting Dimension", r.name, r.modified),
			}
		)
		for r in rows
	]


def _children(child: str, parenttype: str, parents: list, fields: list) -> dict:
	if not parents:
		return {}
	out: dict = {}
	for row in frappe.get_all(
		child, filters={"parenttype": parenttype, "parent": ["in", parents]}, fields=["parent", *fields], order_by="idx asc"
	):
		out.setdefault(row.parent, []).append(row)
	return out
