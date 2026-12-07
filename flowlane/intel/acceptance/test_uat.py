import json

import frappe
from frappe.utils import add_days, getdate

from flowlane.intel.acceptance import artefacts, uat
from flowlane.intel.api import register as api
from flowlane.intel.signoff.test_pack import CONSULTANT, USERS
from flowlane.intel.signoff.test_stages import StageTestCase

OWNER, TESTER, OTHER = USERS["a"], USERS["b"], USERS["c"]
SCENARIO = "Scenario: {0}\nGiven a capex purchase order\nWhen the buyer {1}\nThen {2}"


class UatTestCase(StageTestCase):
	def ready_design(self, draft_extra=False, sign_b=True) -> dict:
		"""Signed A, an approved, built element with an artefact, two Ready tests (one Draft optional), signed B."""
		self.signed("A")
		req, el = self.register()
		t1 = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": req["name"], "title": "Budget code shown", "status": "Ready", "scenario": SCENARIO.format("Budget code shown", "opens it", "the budget code field is shown")})
		t2 = api.save_test({"process_map": self.map, "kind": "Gap", "gap": el["name"], "title": "Budget code saved", "status": "Ready", "expected_chain": ["Purchase Order", "Purchase Receipt"], "scenario": SCENARIO.format("Budget code saved", "saves it", "the budget code is stored")})
		t3 = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": req["name"], "title": "Draft", "scenario": SCENARIO.format("Draft", "x", "y")}) if draft_extra else None
		if t3:
			api.retire_test(t3["name"])  # a schema-3 B covers every live test (R107)
		api.save_gap_element({"name": el["name"], "status": "Built"})
		artefacts.link(el["gap_id"], "Other", "Other", "Budget code spec")
		b = self.signed("B") if sign_b else None
		return {"req": req, "el": el, "tests": [t1, t2, t3], "b": b}

	def new_run(self, **extra) -> dict:
		return api.save_run({"process_map": self.map, "title": "UAT round 1", "business_owner": OWNER, "window_from": "2026-11-01", "window_to": "2026-11-30", **extra})

	def tick_manual(self, run: dict, kind="Entry") -> None:
		doc = frappe.get_doc(uat.RUN, run["name"])
		criteria = [{**c.as_dict(), "met": 1 if (c.kind == kind and not c.auto_key) else c.met} for c in doc.criteria]
		api.save_run({"name": run["name"], "criteria": criteria})

	def started(self, testers=None, **kw) -> tuple[dict, dict]:
		d = self.ready_design(**kw)
		run = self.new_run()
		self.tick_manual(run)
		return d, api.start_run(run["name"], testers or {"*": TESTER})

	def as_user(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")


class TestUat(UatTestCase):
	def test_entry_criteria_block_start(self):
		run = self.new_run()
		self.assertTrue(run["run_id"].startswith("TIC-P2P-UAT"))
		self.assertEqual([c["auto_key"] or "manual" for c in run["criteria"] if c["kind"] == "Entry"], ["a_signed", "b_signed", "gaps_built", "tests_ready", "manual", "manual"])
		with self.assertRaisesRegex(frappe.ValidationError, "No current signed stage A"):
			api.start_run(run["name"], {"*": TESTER})
		self.ready_design(sign_b=False)
		with self.assertRaisesRegex(frappe.ValidationError, "Testers are named"):
			api.start_run(run["name"], {"*": TESTER})
		self.tick_manual(run)
		with self.assertRaisesRegex(frappe.ValidationError, "No signed stage B"):
			api.start_run(run["name"], {"*": TESTER})
		self.assertRaises(frappe.ValidationError, api.save_run, {"process_map": self.map, "title": "x", "business_owner": CONSULTANT})

	def test_start_freezes_packs_and_rows(self):
		d, run = self.started(draft_extra=True)
		self.assertEqual(run["status"], "In Progress")
		self.assertEqual((run["b_pack"], frappe.db.get_value("Intel Signed Pack", run["b_pack"], "base_pack")), (d["b"], run["a_pack"]))
		self.assertEqual([(r["test_id"], r["result"], r["tester"]) for r in run["results"]], [("TIC-P2P-T001a", "Not run", TESTER), ("TIC-P2P-T001b", "Not run", TESTER)])
		self.assertRaises(frappe.ValidationError, api.start_run, run["name"], {"*": TESTER})
		doc = frappe.get_doc(uat.RUN, run["name"])
		doc.a_pack = None
		self.assertRaises(frappe.PermissionError, doc.save)

	def test_result_only_by_tester(self):
		d, run = self.started({"TIC-P2P-T001a": TESTER, "TIC-P2P-T001b": OTHER})
		self.assertRaises(frappe.PermissionError, api.record_result, run["name"], "TIC-P2P-T001a", "Pass")  # System Manager
		doc = frappe.get_doc(uat.RUN, run["name"])
		doc.results[0].result = "Pass"
		self.assertRaises(frappe.PermissionError, doc.save)
		self.assertRaises(frappe.PermissionError, self.as_user, TESTER, api.record_result, run["name"], "TIC-P2P-T001b", "Pass")
		self.assertRaises(frappe.PermissionError, self.as_user, CONSULTANT, api.record_result, run["name"], "TIC-P2P-T001a", "Pass")
		row = self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Pass", "Seen on PO-0001")
		self.assertEqual((row["result"], row["tester"], str(row["tested_on"])), ("Pass", TESTER, str(getdate())))
		frappe.db.set_value("Intel Acceptance Test", d["tests"][1]["name"], "status", "Draft")
		self.assertRaisesRegex(frappe.ValidationError, "not Ready", self.as_user, OTHER, api.record_result, run["name"], "TIC-P2P-T001b", "Pass")

	def test_fail_needs_defect(self):
		_, run = self.started()
		self.assertRaisesRegex(frappe.ValidationError, "names its defect", self.as_user, TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail")
		self.assertRaises(frappe.ValidationError, self.as_user, TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Blocked", "", "DEF-1")
		row = self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail", "Budget code lost", "DEF-1", "P2")
		self.assertEqual((row["defect_open"], row["defect_ref"]), (1, "DEF-1"))
		row = self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Pass", "Re-test after the fix")
		self.assertEqual((row["defect_open"], row["defect_ref"], row["result"]), (0, "DEF-1", "Pass"))

	def test_chain_observed_subsequence(self):
		path = ["Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"]
		self.assertTrue(uat.chain_observed(["Purchase Order", "Purchase Invoice"], path))
		self.assertTrue(uat.chain_observed(path, path))
		self.assertFalse(uat.chain_observed(["Purchase Invoice", "Purchase Order"], path))
		self.assertFalse(uat.chain_observed(["Purchase Order", "Sales Order"], path))
		self.assertFalse(uat.chain_observed([], path))
		sig = "(new) > Material Request | Material Request > Purchase Order [Mapper] | Purchase Order > Payment Entry [Payment Reference] | Purchase Order > Purchase Receipt [Mapper] | Purchase Receipt > Purchase Invoice [Mapper]"
		self.assertEqual(uat.path_from_signature(sig), ["Material Request", "Purchase Order", "Payment Entry", "Purchase Receipt", "Purchase Invoice"])
		self.assertEqual(uat.path_from_signature("(new) > Stock Entry · Manufacture | Stock Entry · Manufacture > Delivery Note [Mapper]"), ["Stock Entry·Manufacture", "Delivery Note"])

	def test_uat_evidence_read_only(self):
		d, run = self.started()
		po = frappe.get_all("Purchase Order", filters={"docstatus": 1}, fields=["name", "owner"], limit=1)[0]
		case = frappe.get_doc({"doctype": "Intel Case", "company": "_Test Intel Co", "cycle": "P2P", "anchor_doctype": "Purchase Order", "anchor_name": po.name, "status": "Open", "first_ts": "2026-11-10 10:00:00", "path_signature": "(new) > Purchase Order | Purchase Order > Purchase Receipt [Mapper]", "fingerprint": "uat-test"})
		case.db_insert()
		frappe.db.set_value("Intel UAT Result", {"parent": run["name"], "test_id": "TIC-P2P-T001b"}, "tester", po.owner)
		last = frappe.db.get_single_value("Intel Settings", "last_mined_at")
		if not last or str(last) < "2026-11-01":  # mined after the window opened (true on any mined site)
			frappe.db.set_single_value("Intel Settings", "last_mined_at", "2026-12-01 00:00:00")
		before = _mining_state()
		out = api.find_evidence(run["name"], "TIC-P2P-T001b")
		self.assertEqual([(c["case"], c["anchor"]["name"]) for c in out["cases"]], [(case.name, po.name)])
		self.assertIsNone(out["note"])
		self.assertEqual(_mining_state(), before)
		row = frappe.db.get_value("Intel UAT Result", {"parent": run["name"], "test_id": "TIC-P2P-T001b"}, ["result", "mined_evidence"], as_dict=True)
		self.assertEqual((row.result, json.loads(row.mined_evidence)), ("Not run", [{"case": case.name, "anchor": po.name}]))
		self.assertEqual(api.find_evidence(run["name"], "TIC-P2P-T001a")["cases"], [])  # no expected chain
		frappe.db.set_value(uat.RUN, run["name"], {"window_from": add_days(getdate(), 1), "window_to": add_days(getdate(), 9)})
		self.assertEqual(api.find_evidence(run["name"], "TIC-P2P-T001b"), {"cases": [], "note": uat.MINE_FIRST})

	def test_uat_sign_blocked_until_all_results(self):
		_, run = self.started()
		name = run["name"]
		self.assertRaises(frappe.PermissionError, api.sign_run, name)  # not the business owner
		self.assertRaisesRegex(frappe.ValidationError, "Not run: TIC-P2P-T001a, TIC-P2P-T001b", self.as_user, OWNER, api.sign_run, name)
		self.as_user(TESTER, api.record_result, name, "TIC-P2P-T001a", "Pass")
		self.as_user(TESTER, api.record_result, name, "TIC-P2P-T001b", "Fail", "", "DEF-2", "P2")
		self.assertRaisesRegex(frappe.ValidationError, "Open P1 / P2", self.as_user, OWNER, api.sign_run, name)
		self.as_user(TESTER, api.record_result, name, "TIC-P2P-T001b", "Fail", "", "DEF-3", "P3")
		self.assertRaisesRegex(frappe.ValidationError, "without an exception note", self.as_user, OWNER, api.sign_run, name)
		self.as_user(TESTER, api.record_result, name, "TIC-P2P-T001b", "Fail", "", "", "", "Cosmetic: label wording, fixed after go-live")
		signed = self.as_user(OWNER, api.sign_run, name)
		self.assertEqual(signed["status"], "Signed")
		self.assertEqual(signed["results_hash"], uat.results_hash(signed["results"]))
		self.assertTrue(all(c["met"] for c in signed["criteria"] if c["kind"] == "Exit"))

	def test_signed_run_frozen(self):
		_, run = self.started()
		name = run["name"]
		for t in ("TIC-P2P-T001a", "TIC-P2P-T001b"):
			self.as_user(TESTER, api.record_result, name, t, "Pass")
		signed = self.as_user(OWNER, api.sign_run, name)
		self.assertRaises(frappe.ValidationError, self.as_user, TESTER, api.record_result, name, "TIC-P2P-T001a", "Fail", "", "DEF-9", "P1")
		self.assertRaises(frappe.ValidationError, api.save_run, {"name": name, "title": "Renamed"})
		doc = frappe.get_doc(uat.RUN, name)
		doc.results[0].evidence = "edited"
		frappe.set_user(TESTER)
		self.assertRaises(frappe.ValidationError, doc.save, ignore_permissions=True)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(uat.RUN, name, "results_hash"), signed["results_hash"])
		self.assertRaises(frappe.ValidationError, api.abandon_run, name)


def _mining_state() -> dict:
	return {dt: frappe.db.sql(f"select count(*), max(modified) from `tab{dt}`")[0] for dt in ("Intel Case", "Intel Doc Link", "Intel Exception")}
