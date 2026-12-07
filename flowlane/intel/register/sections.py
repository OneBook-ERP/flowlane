"""The standard's document sections 0–15 (OneBook Requirement Standard §3) and which view shows which (Plan 11 Task 5).

Every view is generated from the one model; a section without a builder in this version renders a placeholder, never
an empty page. Plans 12 and 13 add builders and the "uat" / "audit" views here.
"""

from collections.abc import Callable
from typing import NamedTuple


class Section(NamedTuple):
	no: int
	key: str
	title: str
	signed_in: str  # "A", "B", "A, B", "after UAT", "builder view only", "—", "audit view"
	client: bool  # shown in the client view


SECTIONS: tuple[Section, ...] = (
	Section(0, "control", "Control & sign-off", "A, B", True),
	Section(1, "context", "Business context", "A", True),
	Section(2, "scope", "Scope", "A", True),
	Section(3, "flow", "Standard To-Be flow", "A", True),
	Section(4, "step_cards", "Step cards", "A", True),
	Section(5, "settings", "Business rules & settings", "A", True),
	Section(6, "roles", "Roles & permissions", "A", True),
	Section(7, "register", "Requirement & gap register", "B", True),
	Section(8, "solution", "Solution design per gap", "builder view only", False),
	Section(9, "outputs", "Reports, prints, notifications", "B", True),
	Section(10, "integrations", "Integrations", "B", True),
	Section(11, "migration", "Data migration", "B", True),
	Section(12, "tests", "Acceptance tests", "B", True),
	Section(13, "uat", "UAT entry/exit & result", "after UAT", True),
	Section(14, "raid", "Assumptions, risks, decisions", "—", False),
	Section(15, "trace", "Traceability", "audit view", False),
)
BY_NO = {s.no: s for s in SECTIONS}
BY_KEY = {s.key: s for s in SECTIONS}
VIEW_SECTIONS: dict[str, tuple[int, ...]] = {
	"client": (0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13),
	"builder": tuple(range(16)),
	"uat": (12, 13),  # Plan 12: the tests with their data, entry / exit criteria and the result
	"audit": (15,),  # traceability plus build completeness
}
PLACEHOLDER = "Not in scope of this version"
# key -> builder(DocContext) -> content dict; filled by register.document
BUILDERS: dict[str, Callable] = {}


def builder(key: str):
	def register(fn):
		BUILDERS[key] = fn
		return fn

	return register
