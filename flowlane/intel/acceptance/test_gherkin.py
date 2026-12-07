import unittest

from flowlane.intel.acceptance import gherkin

GOOD = """
Scenario: Capex PO above budget
  Given a capex purchase order for 6,00,000
  And the budget code CAP-01 has 5,00,000 left
  When the buyer submits it
  Then it is blocked with "Capex orders above budget"
  But the draft is kept
"""


class TestGherkin(unittest.TestCase):
	def test_gherkin_parse_and_reject(self):
		s = gherkin.parse(GOOD)
		self.assertEqual(s.name, "Capex PO above budget")
		self.assertEqual(len(s.given), 2)
		self.assertEqual(s.when, ["the buyer submits it"])
		self.assertEqual(s.then, ['it is blocked with "Capex orders above budget"', "the draft is kept"])
		bad = {
			"": 1,
			"Given a PO": 1,
			"Scenario:\nGiven a\nWhen b\nThen c": 1,
			"Scenario: x\nWhen b\nThen c": 2,
			"Scenario: x\nGiven a\nThen c": 3,
			"Scenario: x\nGiven a\nWhen b": 3,
			"Scenario: x\nGiven a\nWhen b\nThen c\nGiven d": 5,
			"Scenario: x\nAnd a\nWhen b\nThen c": 2,
			"Scenario: x\nGiven a\nWhen b\nThen c\nScenario: y": 5,
			"Scenario: x\nGiven a\nWhen b\nThen c\nthe end": 5,
			"Scenario: x\nGiven a\nWhen \nThen c": 3,
			"Scenario: x": 1,
		}
		for text, line in bad.items():
			with self.assertRaises(gherkin.GherkinError, msg=text) as e:
				gherkin.parse(text)
			self.assertEqual(e.exception.line, line, text)
			self.assertTrue(str(e.exception).startswith(f"Line {line}: "))

	def test_render_is_canonical(self):
		messy = "  scenario:   Capex PO above budget \n\n# note\nGIVEN  a capex purchase order for 6,00,000\n and the budget code CAP-01 has 5,00,000 left\nwhen the buyer submits it\nTHEN it is blocked with \"Capex orders above budget\"\nbut   the draft is kept  "
		text = gherkin.render(gherkin.parse(messy))
		self.assertEqual(text, gherkin.render(gherkin.parse(GOOD)))
		self.assertEqual(
			text.splitlines(),
			[
				"Scenario: Capex PO above budget",
				"  Given a capex purchase order for 6,00,000",
				"  And the budget code CAP-01 has 5,00,000 left",
				"  When the buyer submits it",
				'  Then it is blocked with "Capex orders above budget"',
				"  And the draft is kept",
			],
		)
		self.assertEqual(gherkin.render(gherkin.parse(text)), text)
		self.assertEqual(gherkin.canonical(text), text)

	def test_negative_detected(self):
		self.assertTrue(gherkin.is_negative(gherkin.parse(GOOD)))
		for then in ("the user cannot submit", "it throws an error", "a second receipt is not allowed"):
			self.assertTrue(gherkin.is_negative(gherkin.parse(f"Scenario: n\nGiven a\nWhen b\nThen {then}")), then)
		self.assertFalse(gherkin.is_negative(gherkin.parse("Scenario: p\nGiven a blocked supplier\nWhen b\nThen the PO is saved")))
