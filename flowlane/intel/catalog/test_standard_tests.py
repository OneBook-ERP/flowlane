"""Curated standard test library for P2P and O2C (Plan 13 Task 3), loaded from the OneBook catalog seed."""

import json
from unittest import mock

import frappe

from flowlane.intel.acceptance import library
from flowlane.intel.catalog import onebook, settings
from flowlane.intel.catalog.onebook import rows_of
from flowlane.intel.design.generate import generate_tobe
from flowlane.intel.design.testing import TEST_COMPANY, IntelDesignTestCase, delete_maps

CYCLES = ("P2P", "O2C")


class TestCuratedStandardTests(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.result = onebook.ensure_onebook_catalog()

	def test_every_curated_variant_has_standard_test(self):
		self.assertFalse([s for s in self.result["skipped"] if "Standard tests" in s])
		p2p = self.make_design()
		o2c = generate_tobe("O2C", TEST_COMPANY)
		self.addCleanup(lambda: (frappe.db.rollback(), delete_maps([o2c]), frappe.db.commit()))
		maps = {"P2P": p2p, "O2C": o2c}
		for cycle in CYCLES:
			settings.draft_choices(maps[cycle])  # each {{setting:…}} reads the design's choice
			tests = frappe.get_all(library.STD, filters={"cycle": cycle, "retired": 0}, fields=["std_id", "variant", "scenario_template", "source", "negative"])
			self.assertTrue(all(t.source == "Curated" for t in tests), cycle)
			curated = frappe.get_all("Intel Variant", filters={"cycle": cycle, "curated": 1}, pluck="name")
			self.assertTrue(curated)
			for variant in curated:
				self.assertTrue([t for t in tests if t.variant == variant and not t.negative], f"{variant} has no happy-path test")
			values = library.design_values(maps[cycle], [t.scenario_template for t in tests])
			for t in tests:
				text, missing = library.render_template(t.scenario_template, values)
				self.assertEqual(missing, [], t.std_id)
				self.assertNotIn("{{", text)
		self.assertGreaterEqual(len(frappe.get_all(library.STD, filters={"cycle": "P2P", "retired": 0})), 18)
		self.assertGreaterEqual(len(frappe.get_all(library.STD, filters={"cycle": "O2C", "retired": 0})), 14)

	def test_curated_ids_kept_from_drafts(self):
		for cycle in CYCLES:
			for row in rows_of(f"standard_tests_{cycle.lower()}.json"):
				self.assertTrue(row.get("std_id"), "every curated row names its catalog ID")
				site = frappe.db.get_value(library.STD, row["std_id"], ["draft_key", "source", "retired", "catalog_version"], as_dict=True)
				self.assertEqual((site.draft_key, site.source, site.retired, site.catalog_version), (row["draft_key"], "Curated", 0, self.result["version"]), row["std_id"])
		# drafted Plan 12 IDs curated in place keep their number (R104 draft_key)
		self.assertEqual(frappe.db.get_value(library.STD, {"cycle": "P2P", "draft_key": "path|Standard"}), "STD-P2P-T-01")
		self.assertEqual(frappe.db.get_value(library.STD, {"cycle": "O2C", "draft_key": "path|Cancel & amend"}), "STD-O2C-T-18")
		again = library.load_curated([{**r, "cycle": "P2P"} for r in rows_of("standard_tests_p2p.json")], self.result["version"])
		self.assertEqual((again["created"], again["updated"], again["retired"]), (0, 0, 0))  # idempotent

	def test_validate_curated_rejects_unknown_setting(self):
		good = {"std_id": "STD-P2P-T-90", "variant": "Standard", "title": "t", "draft_key": "k1",
				"scenario_template": "Scenario: t\n  Given Buying Settings is {{setting:Buying Settings.po_required}}\n  When x\n  Then y"}
		self.assertEqual(library.validate_curated([good], {"Standard"}, {"Buying Settings.po_required"}), [])
		bad = {**good, "std_id": "STD-P2P-T-91", "draft_key": "k2", "scenario_template": good["scenario_template"].replace("po_required", "maintain_same_rate")}
		problems = library.validate_curated([good, bad, {**good, "variant": "Nope", "draft_key": "k3", "std_id": "STD-P2P-T-92"}, {**good, "draft_key": "k4"}, {**good, "std_id": "STD-P2P-T-93", "draft_key": "k5", "scenario_template": "Scenario: t\n  Then y"}], {"Standard"}, {"Buying Settings.po_required"})
		self.assertTrue(any("maintain_same_rate is not in the settings inventory" in p for p in problems))
		self.assertTrue(any("unknown variant Nope" in p for p in problems))
		self.assertTrue(any("duplicate std_id" in p for p in problems))
		self.assertTrue(any("Line 2" in p for p in problems))

	def test_drafted_not_in_curated_retired(self):
		for cycle in CYCLES:
			keys = {r["std_id"] for r in rows_of(f"standard_tests_{cycle.lower()}.json")}
			for row in frappe.get_all(library.STD, filters={"cycle": cycle}, fields=["name", "retired", "source"]):
				self.assertEqual(bool(row.retired), row.name not in keys, row.name)
		self.assertEqual(frappe.db.get_value(library.STD, "STD-P2P-T-03", ["retired", "source"]), (1, "Drafted"))
		# a design's Ready instance of a retired library test is left alone (it may be signed in a B)
		ready = frappe.get_all("Intel Acceptance Test", filters={"std_test": "STD-P2P-T-03", "status": "Ready"}, pluck="name")
		self.assertTrue(all(frappe.db.get_value("Intel Acceptance Test", n, "status") == "Ready" for n in ready))
		self.assertTrue(json.loads(frappe.db.get_value(library.STD, "STD-P2P-T-01", "expected_chain")))


class TestCuratedCollision(IntelDesignTestCase):
	"""I5: a curated ID that names another test on the site holds the whole cycle back, visibly, and retires nothing."""

	def test_collision_skips_cycle_and_notes_it(self):
		frappe.set_user("Administrator")
		onebook.ensure_onebook_catalog()
		rows = [{**r, "cycle": "P2P"} for r in rows_of("standard_tests_p2p.json")]
		live = set(frappe.get_all(library.STD, filters={"cycle": "P2P", "retired": 0}, pluck="name"))
		clash = {**rows[0], "draft_key": "path|Somebody else's test"}
		result = library.load_curated([clash, *rows[2:]])  # rows[1] missing: would be retired on a clean load
		self.assertTrue(result["skipped"] and "not loaded" in result["skipped"][0])
		self.assertEqual((result["created"], result["updated"], result["retired"]), (0, 0, 0))
		self.assertEqual(set(frappe.get_all(library.STD, filters={"cycle": "P2P", "retired": 0}, pluck="name")), live)
		with mock.patch.object(library, "load_curated", return_value=result):
			onebook.ensure_onebook_catalog()
		self.assertTrue(any("not loaded" in n for n in onebook.load_notes()))
		self.assertTrue(any("not loaded" in n for n in onebook.design_info(self.make_design())["load_notes"]))
		onebook.ensure_onebook_catalog()  # a clean load replaces the notes
		self.assertFalse(any("not loaded" in n for n in onebook.load_notes()))
