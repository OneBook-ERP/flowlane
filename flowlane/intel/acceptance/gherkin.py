"""Gherkin acceptance scenarios (standard §6, Plan 12 Task 1): a validated structure, never free text.

A scenario is one `Scenario: <name>` line followed by at least one Given, one When and one Then, in that order; `And`
and `But` continue the previous keyword. Blank lines and `#` comments are ignored. `render` gives the canonical text
(one keyword per line, `And` for repeats, whitespace trimmed) — the text that is stored and hashed. Pure: no Frappe.
"""

import re
from dataclasses import dataclass, field

KEYWORDS = ("given", "when", "then")
CONTINUE = ("and", "but")
NEGATIVE = re.compile(r"\b(blocked|is not allowed|throws|cannot)\b", re.I)
STEP = re.compile(r"^(given|when|then|and|but)\b\s*(.*)$", re.I)
SCENARIO = re.compile(r"^scenario\s*:\s*(.*)$", re.I)


class GherkinError(ValueError):
	def __init__(self, message: str, line: int):
		super().__init__(f"Line {line}: {message}")
		self.message, self.line = message, line


@dataclass
class Scenario:
	name: str
	given: list[str] = field(default_factory=list)
	when: list[str] = field(default_factory=list)
	then: list[str] = field(default_factory=list)
	lines: int = 0  # source lines read (blank lines and comments included)


def _clean(text: str) -> str:
	return " ".join((text or "").split())


def parse(text: str) -> Scenario:
	scenario, current, last = None, None, 0
	lines = (text or "").splitlines()
	for no, raw in enumerate(lines, start=1):
		line = _clean(raw)
		if not line or line.startswith("#"):
			continue
		last = no
		head = SCENARIO.match(line)
		if head:
			if scenario is not None:
				raise GherkinError("only one Scenario per test: start another test for a second scenario", no)
			name = _clean(head.group(1))
			if not name:
				raise GherkinError("the scenario needs a name after 'Scenario:'", no)
			scenario = Scenario(name)
			continue
		if scenario is None:
			raise GherkinError("start with 'Scenario: <name>'", no)
		step = STEP.match(line)
		if not step:
			raise GherkinError("each step starts with Given, When, Then, And or But", no)
		keyword, body = step.group(1).lower(), _clean(step.group(2))
		if not body:
			raise GherkinError(f"'{keyword.title()}' needs text", no)
		if keyword in CONTINUE:
			if current is None:
				raise GherkinError(f"'{keyword.title()}' continues a Given, When or Then: none comes before it", no)
			keyword = current
		elif current is not None and KEYWORDS.index(keyword) < KEYWORDS.index(current):
			raise GherkinError(f"'{keyword.title()}' after '{current.title()}': steps go Given, When, Then", no)
		elif current is not None and keyword != current and KEYWORDS.index(keyword) - KEYWORDS.index(current) > 1:
			missing = KEYWORDS[KEYWORDS.index(current) + 1]
			raise GherkinError(f"'{keyword.title()}' before any '{missing.title()}'", no)
		elif current is None and keyword != "given":
			raise GherkinError(f"the first step is a Given, not '{keyword.title()}'", no)
		getattr(scenario, keyword).append(body)
		current = keyword
	if scenario is None:
		raise GherkinError("the scenario is empty: write 'Scenario: <name>' and its steps", max(last, 1))
	for keyword in KEYWORDS:
		if not getattr(scenario, keyword):
			raise GherkinError(f"the scenario needs at least one '{keyword.title()}'", max(last, 1))
	scenario.lines = len(lines)
	return scenario


def render(scenario: Scenario) -> str:
	out = [f"Scenario: {_clean(scenario.name)}"]
	for keyword in KEYWORDS:
		for i, step in enumerate(getattr(scenario, keyword)):
			out.append(f"  {'And' if i else keyword.title()} {_clean(step)}")
	return "\n".join(out)


def canonical(text: str) -> str:
	return render(parse(text))


def is_negative(scenario: Scenario) -> bool:
	return any(NEGATIVE.search(step) for step in scenario.then)


def as_dict(scenario: Scenario) -> dict:
	return {"name": scenario.name, "given": scenario.given, "when": scenario.when, "then": scenario.then, "lines": scenario.lines}
