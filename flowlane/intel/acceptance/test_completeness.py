import json

import frappe

from flowlane.intel.acceptance import artefacts, completeness, uat
from flowlane.intel.acceptance.test_artefacts import custom_field
from flowlane.intel.acceptance.test_uat import OWNER, TESTER, UatTestCase
from flowlane.intel.api import register as api
from flowlane.intel.register.test_requirement import SENIOR
from flowlane.intel.signoff import pack as pk
from flowlane.intel.signoff import stages
from flowlane.intel.signoff.snapshot import SNAPSHOT_SCHEMA, build_snapshot, content_hash, lane_slices, rebuild_args

CODE_WORDS = ("fault", "violation", "error")


def codes(map, code=None):
	found = completeness.check(completeness.collect(map))
	return [f for f in found if f.code == code] if code else found


class TestCompleteness(UatTestCase):
	def test_must_without_test(self):
		must = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want x so that y", "moscow": "Must", "disposition": "Fit"})
		api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want z so that y", "moscow": "Should", "disposition": "Fit"})
		api.save_requirement({"process_map": self.map, "story": "As a CFO I want w so that y", "moscow": "Must", "disposition": "Rejected", "reject_reason": "No"})
		found = codes(self.map, "MUST_WITHOUT_TEST")
		self.assertEqual([(f.ref, f.severity) for f in found], [(must["req_id"], "blocker")])
		scenario = "Scenario: PO from MR\nGiven an approved material request\nWhen the buyer makes a PO\nThen the PO is linked"
		t = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": must["name"], "title": "PO from MR", "scenario": scenario})
		self.assertEqual(len(codes(self.map, "MUST_WITHOUT_TEST")), 1)  # a Draft test does not count
		api.save_test({"name": t["name"], "status": "Ready"})
		self.assertEqual(codes(self.map, "MUST_WITHOUT_TEST"), [])

	def test_gap_without_test_and_artefact(self):
		req = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want a flag so that y", "moscow": "Should", "disposition": "Config"})
		el = api.save_gap_element({"requirement": req["name"], "title": "Flag", "fix_type": "C3"})
		setting = api.save_gap_element({"requirement": req["name"], "title": "Turn on a setting", "fix_type": "S1"})
		t3 = api.save_gap_element({"requirement": req["name"], "title": "Portal", "fix_type": "X3"})
		self.assertEqual({f.ref for f in codes(self.map, "GAP_WITHOUT_TEST")}, {el["gap_id"], setting["gap_id"], t3["gap_id"]})
		self.assertEqual({f.ref for f in codes(self.map, "GAP_WITHOUT_ARTEFACT")}, {el["gap_id"], t3["gap_id"]})  # S1: nothing to build
		self.assertEqual([f.ref for f in codes(self.map, "T3_WITHOUT_APPROVAL")], [t3["gap_id"]])
		self.cover(el)
		artefacts.link(el["gap_id"], "Other", "Other", "Spec")
		api.withdraw_gap_element(t3["name"])
		self.assertEqual({f.ref for f in codes(self.map, "GAP_WITHOUT_TEST")}, {setting["gap_id"]})
		self.assertEqual(codes(self.map, "GAP_WITHOUT_ARTEFACT"), [])
		self.assertEqual(codes(self.map, "T3_WITHOUT_APPROVAL"), [])

	def test_untagged_customisation_is_undocumented(self):
		req, el = self.register(approve=False)  # TIC-P2P-R001-G1
		tagged = custom_field("custom_tic_flag", "Capex flag TIC-P2P-R001-G1")
		ps = frappe.get_doc({"doctype": "Property Setter", "doc_type": "Purchase Order", "doctype_or_field": "DocField", "field_name": "tc_name", "property": "reqd", "value": "1", "property_type": "Check"})
		ps.name = "Purchase Order-tc_name-reqd"
		ps.db_insert()
		note = frappe.get_doc({"doctype": "Notification", "name": "TIC capex alert", "subject": "Capex PO", "document_type": "Purchase Order", "event": "Submit", "channel": "Email", "enabled": 1, "message": "x"})
		note.db_insert()
		api.scan_artefacts(self.map)
		api.link_artefact(el["gap_id"], "Property Setter", "Property Setter", ps.name)
		found = codes(self.map, "UNDOCUMENTED_CUSTOMISATION")
		refs = {f.ref: f for f in found}
		self.assertIn("Notification TIC capex alert", refs)
		self.assertEqual(refs["Notification TIC capex alert"].severity, "info")
		self.assertEqual(refs["Notification TIC capex alert"].message, "Undocumented: Notification TIC capex alert (Notification TIC capex alert)")
		self.assertNotIn(f"Custom Field {tagged}", refs)
		self.assertNotIn(f"Property Setter {ps.name}", refs)
		listed = {(u["ref_doctype"], u["ref_name"]): u for u in api.untagged_customisations(self.map)}
		self.assertEqual(listed[("Notification", "TIC capex alert")]["label"], "Undocumented")
		self.assertEqual(listed[("Notification", "TIC capex alert")]["suggestions"][0]["gap_id"], el["gap_id"])
		summary = api.get_completeness(self.map)
		self.assertEqual(summary["labels"]["UNDOCUMENTED_CUSTOMISATION"], "Undocumented")
		text = json.dumps([f for f in summary["findings"] if f["code"] == "UNDOCUMENTED_CUSTOMISATION"]).lower() + json.dumps(list(listed.values()), default=str).lower()
		for word in CODE_WORDS:
			self.assertNotIn(word, text)

	def test_test_without_result_only_latest_run(self):
		_, run = self.started()
		self.assertEqual({f.ref for f in codes(self.map, "TEST_WITHOUT_RESULT")}, {"TIC-P2P-T001a", "TIC-P2P-T001b"})
		self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Pass")
		self.assertEqual([f.ref for f in codes(self.map, "TEST_WITHOUT_RESULT")], ["TIC-P2P-T001b"])
		later = self.new_run(title="Round 2")
		api.abandon_run(later["name"])
		self.assertEqual(completeness.latest_run(self.map)["run_id"], run["run_id"])
		model = {"requirements": [], "elements": [], "artefacts": [], "tests": [], "records": [], "latest_run": {"run_id": "R2", "results": [{"test_id": "T1", "result": "Not run"}, {"test_id": "T2", "result": "Fail"}]}}
		self.assertEqual([(f.code, f.ref, f.severity) for f in completeness.check(model)], [("TEST_WITHOUT_RESULT", "T1", "blocker")])

	def test_stage_b_blocked_by_missing_tests(self):
		self.signed("A")
		req = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want a budget code so that y", "moscow": "Must", "disposition": "Config"})
		el = api.save_gap_element({"requirement": req["name"], "title": "Budget code", "fix_type": "C3"})
		frappe.set_user(SENIOR)
		api.approve_gap(el["gap_id"], "Approve")
		frappe.set_user("Administrator")
		blockers = stages.stage_b_blockers(self.map)
		self.assertIn(f"{req['req_id']} is Must and has no Ready acceptance test", blockers)
		self.assertIn(f"{el['gap_id']} has no Ready acceptance test", blockers)
		self.assertRaisesRegex(frappe.ValidationError, "has no Ready acceptance test", self.submit_stage, "B")
		t = self.cover(el, status="Draft")
		self.assertTrue(stages.stage_b_blockers(self.map))
		api.save_test({"name": t["name"], "status": "Ready"})
		self.assertEqual(stages.stage_b_blockers(self.map), [])  # no artefact, no UAT yet: neither blocks B
		self.assertTrue(self.signed("B"))

	def test_schema4_tests_in_stage_b(self):
		self.signed("A")
		req, el = self.register()
		std = api.save_test({"process_map": self.map, "kind": "Standard", "std_test": _std(), "title": "Standard path", "status": "Ready", "scenario": "Scenario: Standard path\nGiven a material request\nWhen the buyer orders it\nThen a purchase order exists"})
		api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": req["name"], "title": "Draft one", "scenario": "Scenario: d\nGiven a\nWhen b\nThen c"})
		b3 = build_snapshot(self.map, schema=3, stage="B", base_hash="x")
		b4 = build_snapshot(self.map, stage="B", base_hash="x")
		self.assertNotIn("tests", b3)
		self.assertEqual(sorted(t["test_id"] for t in b4["tests"]), sorted([std["test_id"], "TIC-P2P-T001a"]))
		self.assertEqual(next(t for t in b4["tests"] if t["test_id"] == "TIC-P2P-T001a")["gap_id"], el["gap_id"])
		slices = lane_slices(b4)
		self.assertEqual([t["test_id"] for t in slices[req["lane"]]["tests"]], ["TIC-P2P-T001a"])
		self.assertEqual([t["test_id"] for t in slices["Overall"]["tests"]], [std["test_id"]])
		h3, h4 = content_hash(b3), content_hash(b4)
		gap_test = frappe.db.get_value("Intel Acceptance Test", {"process_map": self.map, "test_id": "TIC-P2P-T001a"})
		api.save_test({"name": gap_test, "expected_chain": ["Purchase Order", "Purchase Receipt"]})
		self.assertEqual(content_hash(build_snapshot(self.map, stage="B", base_hash="x")), h4)
		api.save_test({"name": gap_test, "test_data": "PO for 6,00,000"})
		self.assertNotEqual(content_hash(build_snapshot(self.map, stage="B", base_hash="x")), h4)
		self.assertEqual(content_hash(build_snapshot(self.map, schema=3, stage="B", base_hash="x")), h3)
		b = self.signed("B")
		stored = json.loads(frappe.db.get_value(pk.PACK, b, "snapshot"))
		self.assertEqual((stored["schema"], len(stored["tests"])), (SNAPSHOT_SCHEMA, 2))  # signed at the current schema (5 since Plan 13)
		self.assertEqual(content_hash(build_snapshot(self.map, **rebuild_args(stored))), frappe.db.get_value(pk.PACK, b, "content_hash"))


def _std() -> str:
	"""A library test to adopt (the seeded P2P library, or one made inside the test transaction)."""
	name = frappe.db.get_value("Intel Standard Test", {"cycle": "P2P", "retired": 0}, "name", order_by="std_id asc")
	if name:
		return name
	return frappe.get_doc({"doctype": "Intel Standard Test", "cycle": "P2P", "title": "Standard path", "scenario_template": "Scenario: s\nGiven a\nWhen b\nThen c"}).insert().name
