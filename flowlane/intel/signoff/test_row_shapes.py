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
A_5 = A_4 | {"catalog", "settings"}
B_5 = B_4 | {"outputs", "integrations", "migration"}
SETTING_5 = {"setting", "chosen_value", "recommended_value", "reason"}
OUTPUT_5 = {"output_type", "ref_name", "use", "step_code", "req_id"}
INTEGRATION_5 = {"int_id", "direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_name", "req_id", "status"}
MIGRATION_5 = {"entity", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method", "req_id"}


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

	def test_row_since_pinned(self):
		"""M12: the whole table is pinned; adding a key to a signed section needs a new schema number here."""
		pinned = {
			"steps": {"step_code": 3},
			"requirements": dict.fromkeys(REQUIREMENT_3, 3),
			"gap_elements": dict.fromkeys(("gap_id", "req_id", "behaviour", "fix_type", "tier", "size", "business_reason", "solution_note"), 3),
			"context": dict.fromkeys(("kind", "text", "measure", "sequence"), 3),
			"tests": dict.fromkeys(TEST_4, 4),
			"settings": dict.fromkeys(("setting", "chosen_value", "recommended_value", "reason"), 5),
			"outputs": dict.fromkeys(("output_type", "ref_name", "use", "step_code", "req_id"), 5),
			"integrations": dict.fromkeys(("int_id", "direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_name", "req_id", "status"), 5),
			"migration": dict.fromkeys(("entity", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method", "req_id"), 5),
		}
		self.assertEqual(ROW_SINCE, pinned)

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

	def test_schema5_row_shapes_pinned(self):
		"""Schema 5 (Plan 13) adds stage A `catalog` and `settings`, stage B `outputs`, `integrations` and `migration`;
		every schema-4 row keeps its shape and schema 4 builds exactly as before."""
		from flowlane.intel.catalog import onebook, settings
		from flowlane.intel.register import inventories

		onebook.ensure_onebook_catalog()
		req, _ = self.register()
		settings.draft_choices(self.map)
		api.save_output({"process_map": self.map, "output_type": "Print Format", "ref_name": "PO with capex block", "use": "New", "requirement": req["name"]})
		api.save_integration({"process_map": self.map, "direction": "Both", "system": "Supplier portal"})
		inventories.draft_migration(self.map)
		a = build_snapshot(self.map, schema=5)
		b = build_snapshot(self.map, schema=5, stage="B", base_hash="x")
		self.assertEqual(set(a), A_5)
		self.assertEqual(set(b), B_5)
		self.assertEqual(set(a["catalog"]), {"version", "erpnext_major"})
		self.assertTrue(a["settings"] and all(set(r) == SETTING_5 for r in a["settings"]))
		self.assertEqual([set(r) for r in b["outputs"]], [OUTPUT_5])
		self.assertEqual([set(r) for r in b["integrations"]], [INTEGRATION_5])
		self.assertTrue(b["migration"] and all(set(r) == MIGRATION_5 for r in b["migration"]))
		self.assertTrue(all(set(s) - {"subtype"} == STEP_3 for s in a["steps"]))
		self.assertEqual([set(t) for t in b["tests"]], [TEST_4])
		for key, keys in (("settings", SETTING_5), ("outputs", OUTPUT_5), ("integrations", INTEGRATION_5), ("migration", MIGRATION_5)):
			self.assertEqual(set(row_keys(key, 5)), keys)
			self.assertEqual(row_keys(key, 4), ())
		a4, b4 = build_snapshot(self.map, schema=4), build_snapshot(self.map, schema=4, stage="B", base_hash="x")
		self.assertEqual((set(a4), set(b4)), (A_4, B_4))
		self.assertEqual({k: v for k, v in a.items() if k not in ("schema", "catalog", "settings")}, {k: v for k, v in a4.items() if k != "schema"})
		self.assertEqual({k: v for k, v in b.items() if k not in ("schema", "outputs", "integrations", "migration")}, {k: v for k, v in b4.items() if k != "schema"})
