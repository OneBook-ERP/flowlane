"""Acceptance test records (standard §5 test IDs, §6 Gherkin; Plan 12 Task 1, R103).

Requirement, gap and negative tests are numbered after their requirement: `<CLIENT>-<CYCLE>-T<seq:03d><letter>`
(R014 → T014a, T014b, … z, aa); the letter counter lives on the requirement (`last_test_letter`, row-locked), so a
retired test's ID is never handed out again. A standard test adopted into a design keeps its library ID
(`STD-<CYCLE>-T-<nn>`). IDs, the kind and what a test traces to never change once set; a test is retired, never
deleted (only the purge flag deletes).
"""

import json

import frappe

from flowlane.intel.acceptance import gherkin
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register.requirement import GAP, MIGRATING_FLAG, PURGE_FLAG, REQUIREMENT

TEST = "Intel Acceptance Test"
KINDS = ("Standard", "Requirement", "Gap", "Negative")
IMMUTABLE = ("process_map", "test_id", "kind", "requirement", "gap", "std_test")


def _bypass() -> bool:
	return bool(frappe.flags.get(PURGE_FLAG) or frappe.flags.get(MIGRATING_FLAG))


def next_letter(last: str | None) -> str:
	"""a … z, aa, ab … az, ba … zz, aaa (bijective base 26)."""
	n = 0
	for ch in (last or ""):
		n = n * 26 + (ord(ch) - 96)
	n += 1
	out = ""
	while n:
		n, r = divmod(n - 1, 26)
		out = chr(97 + r) + out
	return out


def next_test_id(requirement: str) -> str:
	req = frappe.db.get_value(REQUIREMENT, requirement, ["client_code", "cycle", "seq", "last_test_letter"], as_dict=True, for_update=True)
	letter = next_letter(req.last_test_letter)
	frappe.db.set_value(REQUIREMENT, requirement, "last_test_letter", letter, update_modified=False)
	return f"{req.client_code}-{req.cycle}-T{int(req.seq):03d}{letter}"


def validate_test(doc) -> None:
	before = doc.get_doc_before_save()
	bypass = _bypass()
	if doc.kind not in KINDS:
		frappe.throw(frappe._("Kind must be one of {0}").format(", ".join(KINDS)))
	_links(doc)
	try:
		parsed = gherkin.parse(doc.scenario)
	except gherkin.GherkinError as e:
		frappe.throw(frappe._("Scenario: {0}").format(str(e)))
	doc.scenario = gherkin.render(parsed)
	doc.negative = 1 if doc.kind == "Negative" or gherkin.is_negative(parsed) else 0
	doc.title = (doc.title or "").strip() or parsed.name
	doc.test_data = (doc.test_data or "").strip() or None
	doc.expected_chain = _chain(doc.expected_chain)
	if before is None:
		if not bypass:
			doc.test_id = None  # an insert never brings its own ID (REST)
		if not doc.test_id:
			doc.test_id = doc.std_test if doc.kind == "Standard" else next_test_id(doc.requirement)
	elif not bypass:
		changed = [f for f in IMMUTABLE if (before.get(f) or None) != (doc.get(f) or None)]
		if changed:
			frappe.throw(frappe._("{0} of an acceptance test cannot change once set").format(", ".join(changed)))
		if before.status == "Retired" and doc.status != "Retired":
			frappe.throw(frappe._("A retired test stays retired: add a new test instead"))
	if frappe.db.exists(TEST, {"process_map": doc.process_map, "test_id": doc.test_id, "name": ["!=", doc.name]}):
		frappe.throw(frappe._("Test {0} already exists in this design").format(doc.test_id))


def _links(doc) -> None:
	if doc.kind == "Standard":
		if not doc.std_test:
			frappe.throw(frappe._("A standard test names its library test"))
		cycle = frappe.db.get_value("Intel Standard Test", doc.std_test, "cycle")
		if cycle != frappe.db.get_value("Flowlane Process Map", doc.process_map, "intel_cycle"):
			frappe.throw(frappe._("Library test {0} is not of this design's cycle").format(doc.std_test))
		doc.requirement = doc.gap = None
		return
	if doc.gap:
		gap = frappe.db.get_value(GAP, doc.gap, ["process_map", "requirement"], as_dict=True)
		if not gap or gap.process_map != doc.process_map:
			frappe.throw(frappe._("Gap element {0} is not part of this design").format(doc.gap))
		if not gap.requirement:
			frappe.throw(frappe._("Gap {0} is not filed under a requirement").format(doc.gap))
		if doc.requirement and doc.requirement != gap.requirement:
			frappe.throw(frappe._("Gap element {0} belongs to {1}, not {2}").format(doc.gap, gap.requirement, doc.requirement))
		doc.requirement = gap.requirement
	elif doc.kind == "Gap":
		frappe.throw(frappe._("A gap test names its gap element"))
	if not doc.requirement:
		frappe.throw(frappe._("A {0} test names its requirement").format(doc.kind.lower()))
	req = frappe.db.get_value(REQUIREMENT, doc.requirement, ["process_map", "step_code"], as_dict=True)
	if not req or req.process_map != doc.process_map:
		frappe.throw(frappe._("Requirement {0} is not part of this design").format(doc.requirement))
	doc.step_code = req.step_code or doc.step_code
	doc.std_test = None


def _chain(value) -> str | None:
	if value in (None, "", "[]"):
		return None
	chain = json.loads(value) if isinstance(value, str) else value
	if not isinstance(chain, list) or not all(isinstance(n, str) and n.strip() for n in chain):
		frappe.throw(frappe._("The expected chain is a list of step names"))
	return json.dumps([n.strip() for n in chain])


def trash_test(doc) -> None:
	if not frappe.flags.get(PURGE_FLAG):
		frappe.throw(frappe._("Test {0} is never deleted: retire it instead").format(doc.test_id or doc.name))


# ---------------------------------------------------------------- legacy acceptance text (Plan 11 migrated gaps)


def legacy_scenario(title: str, step_name: str | None, text: str) -> str:
	return gherkin.render(
		gherkin.Scenario(" ".join(title.split()), [f"{step_name or 'the process'} is in use"], [" ".join(title.split())], [" ".join(text.split())])
	)


def migrate_legacy_acceptance(map: str | None = None) -> int:
	"""A Draft gap test for each legacy element whose acceptance text has no test yet: Given <step> is in use / When
	<title> / Then <the legacy text>. Idempotent; the legacy text itself is kept (old snapshots froze it)."""
	filters = {"legacy": 1, "requirement": ["is", "set"], "acceptance_test": ["is", "set"]}
	if map:
		filters["process_map"] = map
	rows = frappe.get_all(GAP, filters=filters, fields=["name", "process_map", "map_step", "title", "acceptance_test"], order_by="creation asc, name asc")
	done = set(frappe.get_all(TEST, filters={"gap": ["in", [r.name for r in rows] or [""]]}, pluck="gap"))
	created = 0
	previous = frappe.flags.get(MIGRATING_FLAG)
	frappe.flags[MIGRATING_FLAG] = True  # archived designs are migrated too (their history stays complete)
	try:
		with intel_write():
			for r in rows:
				if r.name in done or not (r.acceptance_test or "").strip():
					continue
				step = frappe.db.get_value("Flowlane Map Step", r.map_step, "step_name") if r.map_step else None
				frappe.get_doc(
					{
						"doctype": TEST,
						"process_map": r.process_map,
						"kind": "Gap",
						"gap": r.name,
						"title": r.title,
						"status": "Draft",
						"scenario": legacy_scenario(r.title, step, r.acceptance_test),
					}
				).insert(ignore_permissions=True)
				created += 1
	finally:
		frappe.flags[MIGRATING_FLAG] = previous
	return created
