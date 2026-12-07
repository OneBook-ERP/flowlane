import json

import frappe

from flowlane.intel.acceptance import gherkin, library
from flowlane.intel.acceptance.tests import TEST
from flowlane.intel.api import register as api
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.register.testing import set_client_codes

STANDARD_CHAIN = ["Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"]


def synthetic(rules=None, gates=None) -> dict:
	return {
		"cycle": "TST",
		"variants": [{"name": "TST-Main", "variant": "Main", "steps": [{"from_node": "Order", "to_node": "Receipt", "kind": "Mapper"}]}],
		"codes": {"Order": "TST.01.01", "Receipt": "TST.02.01"},
		"titles": {"TST.01.01": "Order", "TST.02.01": "Receipt"},
		"rules": rules or {},
		"gates": gates or [],
	}


class TestLibrary(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)

	def test_draft_one_happy_path_per_variant(self):
		drafts = library.draft_standard_tests("P2P")
		happy = [d for d in drafts if not d["negative"]]
		self.assertEqual(len(happy), 13)
		self.assertEqual(len({d["variant"] for d in happy}), 13)
		self.assertEqual(drafts[0]["variant"], "P2P-Standard")
		self.assertEqual(drafts[0]["expected_chain"], STANDARD_CHAIN)
		text = drafts[0]["scenario_template"]
		self.assertIn("Given a {{step:P2P.01.01}} with {{mandatory:Material Request}}", text)
		self.assertIn("a {{step:P2P.05.01}} exists linked to the {{step:P2P.04.01}}", text)
		for d in drafts:
			gherkin.parse(library.render_template(d["scenario_template"], {k: "x" for k in library.placeholders(d["scenario_template"])})[0])

	def test_draft_negative_from_blocking_rule(self):
		rules = {
			"Order": [
				{"plain": "Budget Code is not set", "message": "Capex orders need a {0} budget code", "events": ["before_submit"]},
				{"plain": "custom_capex is set", "message": "Raw field names stay in the builder view", "events": ["validate"]},
				{"plain": "Supplier is not set", "message": "A disabled rule is not a test", "events": ["validate"], "disabled": 1},
				{"plain": "Rate is zero", "message": "Only runs when printing documents", "events": ["before_print"]},
			]
		}
		drafts = library.draft_from(synthetic(rules))
		negatives = [d for d in drafts if d["negative"]]
		self.assertEqual(len(negatives), 1)
		n = negatives[0]
		self.assertEqual(n["title"], "Order: blocked when Budget Code is not set")
		self.assertEqual(
			n["scenario_template"].splitlines(),
			[
				"Scenario: Order: blocked when Budget Code is not set",
				"  Given a {{step:TST.01.01}} with {{mandatory:Order}}",
				"  And Budget Code is not set",
				"  When the user submits it",
				'  Then it is blocked with "Capex orders need a … budget code"',
			],
		)
		self.assertEqual((n["step_node"], n["expected_chain"]), ("Order", []))

	def test_setting_placeholder_uses_site_value(self):
		gate = {"settings_doctype": "Buying Settings", "fieldname": "po_required", "label": "PO Required", "from_doctype": "Order", "to_doctype": "Receipt", "effect": "Opens"}
		text = library.draft_from(synthetic(gates=[gate]))[0]["scenario_template"]
		self.assertIn("And Buying Settings 'PO Required' is {{setting:Buying Settings.po_required}}", text)
		values = library.design_values("unused", [text])
		self.assertEqual(values["setting:Buying Settings.po_required"], frappe.db.get_single_value("Buying Settings", "po_required"))
		rendered, missing = library.render_template(text, {"setting:Buying Settings.po_required": "No"})
		self.assertIn("'PO Required' is No", rendered)
		self.assertEqual(missing, ["step:TST.01.01", "mandatory:Order", "step:TST.02.01"])
		self.assertIn("[TST.01.01]", rendered)

	def test_draft_ids_deterministic_and_append_only(self):
		frappe.db.set_value(library.STD, {"cycle": "P2P"}, "source", "Drafted")  # drafting mechanics, before curation (Plan 13)
		library.seed_drafts("P2P")
		ids = self._ids()
		again = library.seed_drafts("P2P")
		self.assertEqual((again["created"], again["retired"]), (0, 0))
		self.assertEqual(self._ids(), ids)
		drafts = library.draft_standard_tests("P2P")
		self.assertEqual(library.seed_rows("P2P", drafts[:-1])["retired"], 1)
		gone = ids[drafts[-1]["draft_key"]]
		self.assertEqual(frappe.db.get_value(library.STD, gone, "retired"), 1)
		extra = {**drafts[0], "title": "Standard: a new curated path", "draft_key": "path|extra"}
		library.seed_rows("P2P", [*drafts, extra])
		self.assertEqual(frappe.db.get_value(library.STD, gone, "retired"), 0)
		new_id = self._ids()["path|extra"]
		self.assertTrue(new_id.startswith("STD-P2P-T-"))
		self.assertGreater(int(new_id.rsplit("-", 1)[1]), max(int(i.rsplit("-", 1)[1]) for i in ids.values()))
		self.assertEqual({k: v for k, v in self._ids().items() if k != "path|extra"}, ids)

	def test_curated_not_overwritten(self):
		library.seed_drafts("P2P")
		name = self._ids()["path|Standard"]
		curated = "Scenario: Curated standard path\nGiven a purchase order\nWhen it is received\nThen stock goes up"
		frappe.db.set_value(library.STD, name, {"source": "Curated", "scenario_template": curated})
		out = library.seed_drafts("P2P")
		self.assertEqual(frappe.db.get_value(library.STD, name, "scenario_template"), curated)
		self.assertEqual(out["created"], 0)

	def _ids(self) -> dict:
		return {r.draft_key: r.name for r in frappe.get_all(library.STD, filters={"cycle": "P2P"}, fields=["name", "draft_key"]) if r.draft_key}


class TestAdopt(IntelDesignTestCase):
	def test_adopt_only_design_variants_and_refreshes_drafts(self):
		frappe.set_user("Administrator")
		set_client_codes()
		map = self.make_design(variants=["Standard", "Direct PO"])
		library.seed_drafts("P2P")
		out = api.adopt_standard_tests(map)
		tests = frappe.get_all(TEST, filters={"process_map": map}, fields=["name", "test_id", "variant", "negative", "scenario", "status", "std_test", "expected_chain"])
		self.assertEqual(out["created"], len(tests))
		happy = [t for t in tests if not t.negative]
		self.assertEqual(sorted(t.variant for t in happy), ["Direct PO", "Standard"])
		self.assertTrue(all(t.test_id == t.std_test and t.test_id.startswith("STD-P2P-T-") for t in tests))
		std = next(t for t in happy if t.variant == "Standard")
		self.assertEqual(json.loads(std.expected_chain), STANDARD_CHAIN)
		self.assertNotIn("{{", "".join(t.scenario for t in tests))
		self.assertIn("Given a Material Request for 10 units of a stock item, with", std.scenario)  # the curated library (Plan 13)
		nodes = set(frappe.get_all("Flowlane Map Step", filters={"process_map": map}, pluck="step_id"))
		for t in tests:
			if t.negative:
				self.assertIn(frappe.db.get_value(library.STD, t.std_test, "step_node"), nodes)
		frappe.db.set_value(TEST, std.name, "scenario", "Scenario: edited\n  Given a\n  When b\n  Then c")
		direct = next(t for t in happy if t.variant == "Direct PO")
		api.save_test({"name": direct.name, "status": "Ready"})
		again = api.adopt_standard_tests(map)
		self.assertEqual(again["created"], 0)
		self.assertEqual(again["refreshed"], len(tests) - 1)
		self.assertEqual(again["skipped"], [direct.test_id])
		self.assertEqual(frappe.db.get_value(TEST, std.name, "scenario"), std.scenario)
		self.assertGreaterEqual(len(api.list_library("P2P")["tests"]), 13)
