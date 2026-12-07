import json

import frappe

from flowlane.intel.api import govern as govern_api
from flowlane.intel.api import pack as pack_api
from flowlane.intel.api import register as api
from flowlane.intel.api.govern_setup import known_lanes
from flowlane.intel.govern import cases, report
from flowlane.intel.register.test_requirement import SENIOR, make_register_users
from flowlane.intel.register.testing import set_client_codes
from flowlane.intel.signoff import pack as pk
from flowlane.intel.signoff import stages
from flowlane.intel.signoff.diff import diff_snapshots
from flowlane.intel.signoff.snapshot import SNAPSHOT_SCHEMA, build_snapshot, content_hash, lane_hashes, lane_slices
from flowlane.intel.signoff.test_pack import CONSULTANT, USERS, PackTestCase

A_KEYS = {"schema", "stage", "cycle", "company", "variants", "steps", "connections", "rules", "roles", "scope", "gates", "step_cards", "context", "catalog", "settings"}  # schema 5 (Plan 13)
B_KEYS = {"schema", "stage", "cycle", "company", "base_hash", "requirements", "gap_elements", "tests", "outputs", "integrations", "migration"}  # schema 5 (Plan 13)


class StageTestCase(PackTestCase):
	def setUp(self):
		super().setUp()
		set_client_codes()
		make_register_users()
		self.po = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Order"})

	def sigs(self, stage="A"):
		frappe.set_user(CONSULTANT)
		scopes = pack_api.prepare_submit(self.map, stage)["scopes"]
		frappe.set_user("Administrator")
		users = list(USERS.values())
		return [{"scope": s, "user": users[i % len(users)], "designation": "Head"} for i, s in enumerate(scopes)]

	def submit_stage(self, stage="A") -> str:
		sigs = self.sigs(stage)
		frappe.set_user(CONSULTANT)
		try:
			return pk.submit_for_review(self.map, sigs, "<svg/>", stage=stage)
		finally:
			frappe.set_user("Administrator")

	def signed(self, stage="A") -> str:
		name = self.submit_stage(stage)
		self.approve_all(name)
		self.assertEqual(frappe.db.get_value(pk.PACK, name, "status"), "Signed")
		return name

	def cover(self, el: dict, status: str = "Ready") -> dict:
		return api.save_test(
			{"process_map": self.map, "kind": "Gap", "gap": el["name"], "status": status, "title": el.get("title") or "Element works",
			 "scenario": f"Scenario: {el.get('title') or 'Element works'}\nGiven a purchase order\nWhen the buyer saves it\nThen the change is in place"}
		)

	def register(self, approve=True) -> tuple[dict, dict]:
		req = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want a budget code on capex POs so that spend is traceable", "moscow": "Must", "disposition": "Config"})
		el = api.save_gap_element({"requirement": req["name"], "title": "Budget code on the PO", "fix_type": "C3", "solution_note": "Custom field"})
		self.cover(el)  # stage B needs a Ready test on every Must requirement and live element (Plan 12)
		if approve:
			frappe.set_user(SENIOR)
			api.approve_gap(el["gap_id"], "Approve")
			frappe.set_user("Administrator")
		return req, el


class TestStages(StageTestCase):
	def test_stage_a_snapshot_keys(self):
		frappe.get_doc({"doctype": "Intel Context Item", "process_map": self.map, "kind": "Outcome", "text": "PO cycle", "measure": "≤ 2 days", "sequence": 1}).insert()
		self.register(approve=False)
		snap = build_snapshot(self.map)
		self.assertEqual(set(snap), A_KEYS)
		self.assertEqual((snap["schema"], snap["stage"]), (SNAPSHOT_SCHEMA, "A"))
		self.assertEqual({s["step_id"]: s["step_code"] for s in snap["steps"]}["Purchase Order"], "P2P.04.01")
		self.assertEqual(snap["context"], [{"kind": "Outcome", "text": "PO cycle", "measure": "≤ 2 days", "sequence": 1}])
		self.assertEqual(lane_slices(snap)["Overall"]["context"], snap["context"])
		self.assertNotIn("gaps", lane_slices(snap)["Overall"])
		self.assertEqual(set(build_snapshot(self.map, schema=2)), A_KEYS - {"stage", "context", "catalog", "settings"} | {"gaps"})

	def test_stage_b_snapshot_keys_and_base_hash(self):
		req, el = self.register()
		snap = build_snapshot(self.map, stage="B")
		self.assertEqual(set(snap), B_KEYS)
		self.assertIsNone(snap["base_hash"])  # no signed A yet
		a = self.signed("A")
		snap = build_snapshot(self.map, stage="B")
		self.assertEqual(snap["base_hash"], frappe.db.get_value(pk.PACK, a, "content_hash"))
		self.assertEqual(snap["requirements"], [{"req_id": req["req_id"], "step_code": "P2P.04.01", "lane": req["lane"], "story": req["story"], "moscow": "Must", "disposition": "Config", "req_class": "Solution", "business_reason": None, "solution_note": None, "reject_reason": None}])
		self.assertEqual(snap["gap_elements"], [{"gap_id": el["gap_id"], "req_id": req["req_id"], "behaviour": "Budget code on the PO", "fix_type": "C3", "tier": "T1", "size": "XS", "business_reason": None, "solution_note": "Custom field"}])
		slices = lane_slices(snap)
		self.assertEqual(set(slices), {req["lane"], "Overall"})
		self.assertEqual(slices[req["lane"]]["gap_elements"], snap["gap_elements"])
		self.assertEqual(slices["Overall"]["base_hash"], snap["base_hash"])
		api.withdraw_gap_element(el["name"])
		self.assertEqual(build_snapshot(self.map, stage="B")["gap_elements"], [])

	def test_builder_fields_do_not_change_stage_b_hash(self):
		req, el = self.register()
		h = lambda: content_hash(build_snapshot(self.map, stage="B", base_hash="a"))  # noqa: E731
		before = h()
		api.save_gap_element({"name": el["name"], "design_notes": "validate hook", "needs": ["new_field"], "status": "Built"})
		frappe.db.set_value("Intel Gap", el["name"], {"proposal_basis": "x", "approval_comment": "y", "approved_on": "2026-01-01"})
		self.assertEqual(h(), before)
		for doctype, name, field, value in (
			("Intel Requirement", req["name"], "story", "As a buyer I want a budget code so that x"),
			("Intel Requirement", req["name"], "moscow", "Should"),
			("Intel Requirement", req["name"], "disposition", "Gap"),
			("Intel Gap", el["name"], "fix_type", "C2"),
			("Intel Gap", el["name"], "size", "S"),
			("Intel Gap", el["name"], "business_reason", "Audit"),
		):
			old = frappe.db.get_value(doctype, name, field)
			frappe.db.set_value(doctype, name, field, value)
			self.assertNotEqual(h(), before, field)
			frappe.db.set_value(doctype, name, field, old)
			self.assertEqual(h(), before, field)

	def test_stage_b_requires_current_signed_a(self):
		self.register()
		self.assertIn("Stage A is not signed yet: sign A first", stages.stage_b_blockers(self.map))
		self.assertRaisesRegex(frappe.ValidationError, "sign A first", self.submit_stage, "B")
		a = self.signed("A")
		self.assertEqual(stages.current_a_pack(self.map), a)
		self.assertEqual(stages.stage_b_blockers(self.map), [])
		frappe.get_doc({"doctype": "Intel Scope Item", "process_map": self.map, "kind": "Out of scope", "text": "Imports"}).insert()
		self.assertIsNone(stages.current_a_pack(self.map))
		self.assertIn("Stage A changed since it was signed: re-sign A first", stages.stage_b_blockers(self.map))
		self.assertRaisesRegex(frappe.ValidationError, "re-sign A first", self.submit_stage, "B")

	def test_stage_b_blockers_list_gap_ids(self):
		self.signed("A")
		bare = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want x so that y", "moscow": "Must", "disposition": "Gap"})
		t3 = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want a portal so that y", "moscow": "Should", "disposition": "Gap"})
		el = api.save_gap_element({"requirement": t3["name"], "title": "Supplier portal", "fix_type": "I2"})
		blank = api.save_gap_element({"requirement": t3["name"], "title": "Something"})
		text = "\n".join(stages.stage_b_blockers(self.map))
		self.assertIn(bare["req_id"], text)
		self.assertIn(f"not approved by a senior consultant: {el['gap_id']}, {blank['gap_id']}", text)
		self.assertIn(f"without a fix type: {blank['gap_id']}", text)
		self.assertIn(f"{el['gap_id']} is T3: the requirement must be Must", text)
		self.assertRaisesRegex(frappe.ValidationError, el["gap_id"], self.submit_stage, "B")
		frappe.set_user(CONSULTANT)
		self.assertTrue(pack_api.prepare_submit(self.map, "B")["blockers"])

	def test_stage_versions_numbered_per_group(self):
		a1 = self.signed("A")
		self.register()
		b1 = self.signed("B")
		self.assertEqual([frappe.db.get_value(pk.PACK, n, ["version", "stage", "base_pack"]) for n in (a1, b1)], [("1.0", "A", None), ("1.0", "B", a1)])
		a2 = self.submit_stage("A")  # A may be in review while B is signed: separate groups
		self.assertEqual(frappe.db.get_value(pk.PACK, a2, "version"), "1.1")
		self.approve_all(a2)
		self.assertEqual(frappe.db.get_value(pk.PACK, a1, "status"), "Superseded")
		self.assertEqual(frappe.db.get_value(pk.PACK, b1, "status"), "Superseded")  # a B on the old A is stale (I1)
		b2 = self.signed("B")
		self.assertEqual((frappe.db.get_value(pk.PACK, b2, "version"), frappe.db.get_value(pk.PACK, b2, "previous_pack")), ("1.1", b1))
		self.assertEqual(frappe.db.get_value(pk.PACK, b1, "status"), "Superseded")
		self.assertEqual(frappe.db.get_value(pk.PACK, a2, "status"), "Signed")
		versions = pack_api.get_pack(b2)["versions"]
		self.assertEqual({v["stage"] for v in versions}, {"B"})

	def test_stage_b_pack_not_governed(self):
		a = self.signed("A")
		self.register()
		b = self.signed("B")
		later = frappe.utils.add_days(frappe.utils.now_datetime(), 1)
		self.assertEqual(cases.pack_in_force("P2P", "_Test Intel Co", later), a)
		summaries = govern_api.list_summaries()
		self.assertIn(a, summaries)
		self.assertNotIn(b, summaries)
		self.assertNotIn(b, [v.name for v in report.pack_versions(frappe._dict(cycle="P2P", company="_Test Intel Co"))])
		frappe.db.set_value(pk.PACK, b, "snapshot", json.dumps({"steps": [{"lane": "_Only In B"}], "roles": []}))
		self.assertNotIn("_Only In B", known_lanes())
		self.assertEqual(pk.GOVERNED_STAGES, ("Full", "A"))

	def test_schema2_slices_unchanged(self):
		for p in frappe.get_all(pk.PACK, fields=["name", "snapshot", "content_hash", "lane_hashes"]):
			snap = json.loads(p.snapshot)
			self.assertEqual(content_hash(snap), p.content_hash, p.name)
			self.assertEqual(lane_hashes(snap), json.loads(p.lane_hashes), p.name)
		snap2 = build_snapshot(self.map, schema=2)
		self.assertIn("gaps", lane_slices(snap2)["Overall"])
		self.assertNotIn("context", lane_slices(snap2)["Overall"])
		self.assertTrue(all("step_code" not in s for s in snap2["steps"]))
		self.assertTrue(all(frappe.db.get_value(pk.PACK, p, "stage") for p in frappe.get_all(pk.PACK, pluck="name")))

	def test_app_versions_frozen_not_hashed(self):
		name = self.submit_stage("A")
		doc = frappe.get_doc(pk.PACK, name)
		versions = json.loads(doc.app_versions)
		self.assertEqual(versions["frappe"], frappe.__version__)
		self.assertIn("flowlane", versions)
		self.assertNotIn("app_versions", doc.snapshot)
		self.assertEqual(content_hash(json.loads(doc.snapshot)), doc.content_hash)
		doc.app_versions = "{}"
		self.assertRaises(frappe.ValidationError, doc.save, ignore_permissions=True)

	def test_diff_reports_requirement_changes(self):
		req, el = self.register()
		old = build_snapshot(self.map, stage="B", base_hash="a")
		api.save_requirement({"name": req["name"], "moscow": "Should"})
		other = api.save_requirement({"process_map": self.map, "story": "As a CFO I want a monthly review so that y", "disposition": "Fit"})
		api.save_gap_element({"name": el["name"], "fix_type": "C2"})
		d = diff_snapshots(old, build_snapshot(self.map, stage="B", base_hash="a"))
		self.assertEqual([c["key"] for c in d["changed"]["requirements"]], [req["req_id"]])
		self.assertEqual([r["req_id"] for r in d["added"]["requirements"]], [other["req_id"]])
		self.assertEqual(d["changed"]["gap_elements"][0]["new"]["fix_type"], "C2")
		self.assertEqual(d["changed_lanes"], sorted({req["lane"], "Overall"}))
