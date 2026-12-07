"""Golden row shapes of snapshot schema 3 (I6): a later plan that adds a row key must gate it in ROW_SINCE with a new
schema number, or this test fails — stored schema-3 packs then keep rebuilding to their hash."""

import frappe

from flowlane.intel.api import register as api
from flowlane.intel.signoff.snapshot import ROW_SINCE, build_snapshot, row_keys
from flowlane.intel.signoff.test_stages import StageTestCase

STEP_3 = {"step_id", "name", "doctype", "lane", "intel_state", "step_code"}  # + "subtype" on sub-typed steps
REQUIREMENT_3 = {"req_id", "step_code", "lane", "story", "moscow", "disposition", "req_class", "business_reason", "solution_note", "reject_reason"}
ELEMENT_3 = {"gap_id", "req_id", "behaviour", "fix_type", "tier", "size", "business_reason", "solution_note"}
CONTEXT_3 = {"kind", "text", "measure", "sequence"}
A_3 = {"schema", "stage", "cycle", "company", "variants", "steps", "connections", "rules", "roles", "scope", "gates", "step_cards", "context"}
B_3 = {"schema", "stage", "cycle", "company", "base_hash", "requirements", "gap_elements"}
B_4 = B_3 | {"tests"}
A_4 = A_3
TEST_4 = {"test_id", "kind", "req_id", "gap_id", "std_id", "step_code", "title", "scenario", "test_data", "negative"}


class TestRowShapes(StageTestCase):
	def test_schema3_row_shapes_pinned(self):
		frappe.get_doc({"doctype": "Intel Context Item", "process_map": self.map, "kind": "Outcome", "text": "PO cycle", "measure": "2 days", "sequence": 1}).insert()
		req, _ = self.register()
		api.save_requirement({"process_map": self.map, "story": "As a CFO I want a review so that y", "disposition": "Fit"})
		a = build_snapshot(self.map, schema=3)
		b = build_snapshot(self.map, schema=3, stage="B", base_hash="x")
		self.assertEqual(set(a), A_3)
		self.assertEqual(set(b), B_3)
		self.assertTrue(all(set(s) - {"subtype"} == STEP_3 for s in a["steps"]))
		self.assertTrue(all(set(r) == REQUIREMENT_3 for r in b["requirements"]))
		self.assertTrue(all(set(e) == ELEMENT_3 for e in b["gap_elements"]))
		self.assertTrue(all(set(c) == CONTEXT_3 for c in a["context"]))
		self.assertEqual(len(b["requirements"]), 2)

	def test_row_keys_versioned(self):
		self.assertEqual(set(row_keys("requirements", 3)), REQUIREMENT_3)
		self.assertEqual(row_keys("requirements", 2), ())
		self.assertEqual(set(row_keys("steps", 3)), {"step_code"})
		self.assertEqual(row_keys("steps", 2), ())
		self.assertTrue(all("step_code" not in s for s in build_snapshot(self.map, schema=2)["steps"]))
		self.assertTrue({"steps", "requirements", "gap_elements", "context", "tests"} <= set(ROW_SINCE))
		self.assertEqual(set(row_keys("tests", 4)), TEST_4)
		self.assertEqual(row_keys("tests", 3), ())

	def test_schema4_row_shapes_pinned(self):
		"""Schema 4 (Plan 12) adds only stage B `tests`; every schema-3 row keeps its shape."""
		req, _ = self.register()
		a = build_snapshot(self.map, schema=4)
		b = build_snapshot(self.map, schema=4, stage="B", base_hash="x")
		self.assertEqual(set(a), A_4)
		self.assertEqual(set(b), B_4)
		self.assertEqual(a["schema"], 4)
		self.assertTrue(all(set(s) - {"subtype"} == STEP_3 for s in a["steps"]))
		self.assertTrue(all(set(r) == REQUIREMENT_3 for r in b["requirements"]))
		self.assertTrue(all(set(e) == ELEMENT_3 for e in b["gap_elements"]))
		self.assertEqual([set(t) for t in b["tests"]], [TEST_4])
		self.assertEqual({k: v for k, v in a.items() if k != "schema"}, {k: v for k, v in build_snapshot(self.map, schema=3).items() if k != "schema"})
