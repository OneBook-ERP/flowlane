"""Per-DocType lifecycle: docstatus, active workflow and ERPNext's status rules in plain words."""

import re

import frappe

from flowlane.intel.graph.site_config import workflows_for

CLAUSE_SPLIT = re.compile(r"\s+and\s+")


def build_lifecycle(doctype: str) -> dict:
	workflows = workflows_for(doctype)
	phrases = frappe.get_all("Intel Phrase", fields=["pattern", "is_regex", "plain_text"], order_by="name asc")
	return {
		"doctype": doctype,
		"docstatus": _docstatus(doctype),
		"workflow": workflows[0] if workflows else None,
		"statuses": [_status(status, rule, phrases) for status, rule in _status_map(doctype)],
	}


def _docstatus(doctype: str) -> list[dict]:
	states = [{"value": 0, "label": "Draft"}]
	if frappe.get_meta(doctype).is_submittable:
		states += [{"value": 1, "label": "Submitted"}, {"value": 2, "label": "Cancelled"}]
	return states


def _status_map(doctype: str) -> list:
	try:
		from erpnext.controllers.status_updater import status_map
	except ImportError:
		return []
	return status_map.get(doctype, [])


def _status(status: str, rule: str | None, phrases: list) -> dict:
	return {"status": status, "rule_raw": rule, "rule_plain": _plain(rule, phrases)}


def _plain(rule: str | None, phrases: list) -> str | None:
	if not rule:
		return None
	text = rule.removeprefix("eval:").strip().replace("self.", "")
	return ", ".join(_clause_plain(clause.strip(), phrases) for clause in CLAUSE_SPLIT.split(text))


def _clause_plain(clause: str, phrases: list) -> str:
	for phrase in phrases:
		if _matches(phrase, clause):
			return phrase.plain_text
	return clause


def _matches(phrase, clause: str) -> bool:
	if phrase.is_regex:
		return bool(re.search(phrase.pattern, clause))
	return phrase.pattern == clause
