from frappe.tests import UnitTestCase

from flowlane.intel.register import fixtypes
from flowlane.intel.register.requirement import disposition_warnings, effort_share, quality_warnings

STANDARD = [
	("S0", ("T0",), ("0",)),
	("S1", ("T0",), ("XS",)),
	("P1", ("T0",), ("XS",)),
	("C1", ("T0",), ("XS", "S")),
	("C2", ("T1",), ("XS",)),
	("C3", ("T1",), ("XS", "S")),
	("C4", ("T1",), ("S",)),
	("C5", ("T1",), ("XS", "S")),
	("C6", ("T1",), ("S", "M")),
	("C7", ("T1", "T2"), ("S", "M")),
	("X1", ("T2",), ("S",)),
	("X2", ("T2",), ("S", "M")),
	("X3", ("T3",), ("M", "L", "XL")),
	("I1", ("T1", "T2"), ("S", "M")),
	("I2", ("T3",), ("L", "XL")),
	("D1", ("T0",), ("S", "M")),
	("D2", ("T2", "T3"), ("M", "L")),
	("M1", ("T2",), ("S",)),
]


class TestFixTypes(UnitTestCase):
	def test_eighteen_fix_types_exactly(self):
		self.assertEqual([(f.code, f.tiers, f.sizes) for f in fixtypes.FIX_TYPES.values()], STANDARD)
		self.assertEqual(list(fixtypes.FIX_TYPES), [row[0] for row in STANDARD])
		self.assertEqual(fixtypes.SIZE_HOURS, {"0": 0, "XS": 1, "S": 5, "M": 16, "L": 52, "XL": 80})
		self.assertEqual(fixtypes.default_tier("C7"), "T1")
		self.assertEqual(fixtypes.default_tier("D2"), "T2")
		self.assertEqual(len(fixtypes.NEEDS), 22)
		self.assertTrue(set(fixtypes.NEEDS.values()) <= set(fixtypes.FIX_TYPES))
		self.assertEqual(set(fixtypes.NEED_LABELS), set(fixtypes.NEEDS))

	def test_propose_single_need(self):
		cases = {
			"field_mandatory": "C2",
			"new_field": "C3",
			"approval": "C4",
			"alert": "C5",
			"print": "C6",
			"validation": "X2",
			"cross_doc_automation": "X3",
		}
		for need, code in cases.items():
			p = fixtypes.propose_fix_type([need])
			self.assertEqual(p["code"], code, need)
			self.assertEqual(p["tier"], fixtypes.default_tier(code))
			self.assertFalse(p["split_hint"])
			self.assertEqual(p["basis"], [f"{need} → {code}"])
		self.assertIsNone(fixtypes.propose_fix_type([]))
		self.assertIsNone(fixtypes.propose_fix_type([], []))

	def test_propose_takes_riskiest_and_hints_split(self):
		p = fixtypes.propose_fix_type(["new_field", "alert", "validation"])
		self.assertEqual((p["code"], p["tier"], p["split_hint"]), ("X2", "T2", True))
		p = fixtypes.propose_fix_type(["alert", "assignment"])  # one code: no split
		self.assertEqual((p["code"], p["split_hint"]), ("C5", False))
		p = fixtypes.propose_fix_type(["new_field"], [{"kind": "Workflow", "label": "PO Approval", "origin": "Configured"}])
		self.assertEqual(p["code"], "C4")
		self.assertIn("Workflow PO Approval → approval", p["basis"])
		self.assertTrue(p["split_hint"])

	def test_needs_from_step_card_evidence(self):
		items = [
			{"key": "f:custom_capex", "kind": "Custom Field", "label": "custom_capex", "origin": "Configured"},
			{"key": "f:schedule_date:reqd", "kind": "Property Setter", "label": "schedule_date: reqd 0 → 1", "origin": "Configured"},
			{"key": "f:x:label", "kind": "Property Setter", "label": "x: label A → B", "origin": "Configured"},
			{"key": "wf", "kind": "Workflow", "label": "PO Approval", "origin": "Configured"},
			{"key": "n", "kind": "Notification", "label": "Capex PO", "origin": "Configured"},
			{"key": "a", "kind": "Assignment Rule", "label": "Capex", "origin": "Configured"},
			{"key": "pf", "kind": "Print Format", "label": "Capex PO", "origin": "Configured"},
			{"key": "cs", "kind": "Client Script", "label": "PO hints", "origin": "Configured"},
			{"key": "b", "kind": "Button", "label": "GRN", "origin": "Configured"},
			{"key": "ss", "kind": "Server Script", "label": "Budget (Before Save)", "origin": "Configured"},
			{"key": "r1", "kind": "Rule (Server Script)", "label": "Over budget", "origin": "Configured"},
			{"key": "r2", "kind": "Rule (Python)", "label": "Custom check", "origin": "Custom"},
			{"key": "h", "kind": "Hook", "label": "on_submit", "origin": "Custom"},
			{"key": "perm", "kind": "Custom DocPerm", "label": "Permissions customised", "origin": "Configured"},
			{"key": "wh", "kind": "Webhook", "label": "Supplier sync", "origin": "Configured"},
			{"key": "nr", "kind": "Naming Rule", "label": "PO-.###", "origin": "Configured"},
			{"key": "ad", "kind": "Accounting Dimension", "label": "Branch", "origin": "Configured"},
		]
		self.assertEqual(
			[fixtypes.need_from_item(i) for i in items],
			[
				"new_field", "field_mandatory", "field_property", "approval", "alert", "assignment", "print", "ux_hint",
				"ux_hint", "validation", "validation", "cross_doc_automation", "cross_doc_automation", "permission",
				"integration_standard", "setting", "setting",
			],
		)
		needs = fixtypes.needs_from_evidence(items)
		self.assertEqual(needs[0], "setting")  # preference order
		self.assertEqual(needs[-1], "integration_standard")  # I1 comes after X3 in the standard's table order
		self.assertEqual(len(needs), len(set(needs)))
		self.assertEqual(fixtypes.propose_fix_type([], items)["code"], "X3")  # the highest tier wins over table order (R79)
		self.assertEqual(fixtypes.propose_fix_type(["integration_standard", "new_field"])["code"], "I1")

	def test_size_band_warning(self):
		self.assertIsNone(fixtypes.size_warning("C3", "S"))
		self.assertIn("outside", fixtypes.size_warning("C3", "M"))
		self.assertIn("change request", fixtypes.size_warning("X3", "XL"))
		self.assertIsNone(fixtypes.size_warning("X3", "L"))
		self.assertIsNone(fixtypes.size_warning(None, "S"))

	def test_effort_share_must_over_60_warns(self):
		share = effort_share([{"moscow": "Must", "size": "M"}, {"moscow": "Should", "size": "S"}, {"moscow": "Could", "size": "XS"}, {"moscow": "Won't", "size": "XL"}])
		self.assertEqual(share["total_hours"], 22)
		self.assertEqual(share["must_pct"], 72.7)
		self.assertEqual(share["could_pct"], 4.5)
		self.assertIn("60", share["warning"])
		share = effort_share([{"moscow": "Must", "size": "S"}, {"moscow": "Should", "size": "S"}])
		self.assertEqual(share["must_pct"], 50.0)
		self.assertIsNone(share["warning"])
		self.assertEqual(effort_share([])["must_pct"], 0)

	def test_quality_warnings(self):
		good = "As a buyer I want the PO to carry a budget code so that capex spend is traceable"
		self.assertEqual(quality_warnings(good), [])
		self.assertTrue(any("so that" in w for w in quality_warnings("As a buyer I want a budget code")))
		self.assertTrue(any("Not singular" in w for w in quality_warnings("As a buyer I want to create and approve POs so that it is quick")))
		self.assertTrue(any("vague" in w for w in quality_warnings("As a buyer I want an easy, user-friendly PO screen so that buying is fast")))
		self.assertEqual(quality_warnings("As a buyer I want terms and conditions printed so that suppliers see them"), [])
		self.assertEqual(disposition_warnings("Fit", ["C3"]), ["Fit, but an element needs more than the standard (S0)"])
		self.assertEqual(disposition_warnings("Config", [("C7", "T2")]), ["Config, but an element is scripted or coded (T2 / T3): is it a Gap?"])
		self.assertEqual(disposition_warnings("Config", ["C3"]), [])
		self.assertEqual(disposition_warnings("Gap", []), ["Gap without a gap element"])
