import frappe

from flowlane.intel.acceptance import tests as at
from flowlane.intel.api import design as design_api
from flowlane.intel.api import register as api
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.register.migrate import migrate_gaps
from flowlane.intel.register.testing import set_client_codes

SCENARIO = "Scenario: Capex flag\nGiven a purchase order\nWhen the buyer ticks capex\nThen the order is marked capex"


class AcceptanceTestCase(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		set_client_codes()
		self.map = self.make_design()
		self.po = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Order"})

	def requirement(self, story="As a buyer I want a capex flag so that assets are visible", **extra) -> dict:
		return api.save_requirement({"process_map": self.map, "map_step": self.po, "story": story, "moscow": "Must", "disposition": "Config", **extra})

	def element(self, req: dict, title="Capex flag", fix_type="C3") -> dict:
		return api.save_gap_element({"requirement": req["name"], "title": title, "fix_type": fix_type})

	def add_test(self, scenario=SCENARIO, **values) -> dict:
		return api.save_test({"process_map": self.map, "scenario": scenario, "title": values.pop("title", "Capex flag"), **values})


class TestAcceptanceTests(AcceptanceTestCase):
	def test_test_ids_follow_requirement(self):
		r1 = self.requirement()
		g1 = self.element(r1)
		r2 = self.requirement("As a CFO I want a budget code so that spend is traced")
		a = self.add_test(kind="Requirement", requirement=r1["name"])
		b = self.add_test(kind="Gap", gap=g1["name"], status="Ready")
		c = self.add_test("Scenario: No capex without code\nGiven a capex order\nWhen it is submitted without a code\nThen it is blocked", kind="Negative", requirement=r1["name"])
		d = self.add_test(kind="Requirement", requirement=r2["name"])
		self.assertEqual([a["test_id"], b["test_id"], c["test_id"], d["test_id"]], ["TIC-P2P-T001a", "TIC-P2P-T001b", "TIC-P2P-T001c", "TIC-P2P-T002a"])
		self.assertEqual((b["requirement"], b["step_code"], c["negative"], a["negative"]), (r1["name"], "P2P.04.01", 1, 0))
		forged = frappe.get_doc({"doctype": at.TEST, "process_map": self.map, "kind": "Requirement", "requirement": r1["name"], "title": "x", "scenario": SCENARIO, "test_id": "TIC-P2P-T999z"}).insert()
		self.assertEqual(forged.test_id, "TIC-P2P-T001d")
		self.assertEqual(at.next_letter("z"), "aa")
		self.assertEqual(at.next_letter("az"), "ba")
		self.assertEqual(at.next_letter("zz"), "aaa")
		doc = frappe.get_doc(at.TEST, a["name"])
		doc.requirement = r2["name"]
		self.assertRaises(frappe.ValidationError, doc.save)
		self.assertRaises(frappe.ValidationError, self.add_test, "Scenario: x\nGiven a\nThen c", kind="Requirement", requirement=r1["name"])
		self.assertRaises(frappe.ValidationError, self.add_test, kind="Gap", requirement=r1["name"])

	def test_test_ids_never_reused(self):
		r1 = self.requirement()
		a = self.add_test(kind="Requirement", requirement=r1["name"])
		retired = api.retire_test(a["name"])
		self.assertEqual((retired["status"], retired["test_id"]), ("Retired", "TIC-P2P-T001a"))
		self.assertRaises(frappe.ValidationError, api.save_test, {"name": a["name"], "status": "Draft"})
		self.assertRaises(frappe.ValidationError, frappe.delete_doc, at.TEST, a["name"])
		self.assertEqual(self.add_test(kind="Requirement", requirement=r1["name"])["test_id"], "TIC-P2P-T001b")
		doc = frappe.get_doc("Intel Requirement", r1["name"])
		doc.last_test_letter = ""
		doc.save()
		self.assertEqual(frappe.db.get_value("Intel Requirement", r1["name"], "last_test_letter"), "b")

	def test_parse_scenario_endpoint(self):
		ok = api.parse_scenario(SCENARIO)
		self.assertTrue(ok["ok"])
		self.assertEqual(ok["scenario"]["then"], ["the order is marked capex"])
		bad = api.parse_scenario("Scenario: x\nGiven a\nThen c")
		self.assertEqual((bad["ok"], bad["line"]), (False, 3))

	def test_legacy_acceptance_becomes_draft_test(self):
		design_api.save_gap({"process_map": self.map, "map_step": self.po, "gap_type": "Print Format", "title": "GRN print format", "acceptance_test": "Prints vehicle no\nand gate entry no"})
		migrate_gaps(self.map)
		self.assertEqual(at.migrate_legacy_acceptance(self.map), 1)
		self.assertEqual(at.migrate_legacy_acceptance(self.map), 0)
		t = frappe.get_all(at.TEST, filters={"process_map": self.map}, fields=["kind", "status", "test_id", "scenario", "requirement"])[0]
		self.assertEqual((t.kind, t.status, t.test_id), ("Gap", "Draft", "TIC-P2P-T001a"))
		self.assertEqual(
			t.scenario.splitlines(),
			["Scenario: GRN print format", "  Given Purchase Order is in use", "  When GRN print format", "  Then Prints vehicle no and gate entry no"],
		)
		self.assertEqual(api.list_tests(self.map)["tests"][0]["test_id"], "TIC-P2P-T001a")
