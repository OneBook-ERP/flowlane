import json

import frappe
from frappe.utils import add_days, getdate

from flowlane.intel.acceptance import artefacts, uat
from flowlane.intel.api import register as api
from flowlane.intel.register.test_requirement import ANALYST, SENIOR
from flowlane.intel.signoff.test_pack import CONSULTANT, USERS, make_user
from flowlane.intel.signoff.test_stages import StageTestCase

OWNER, TESTER, OTHER = USERS["a"], USERS["b"], USERS["c"]
SCENARIO = "Scenario: {0}\nGiven a capex purchase order\nWhen the buyer {1}\nThen {2}"


class UatTestCase(StageTestCase):
	def ready_design(self, draft_extra=False, sign_b=True) -> dict:
		"""Signed A, an approved, built element with an artefact, two Ready tests (one Draft optional), signed B."""
		self.signed("A")
		req, el = self.register()  # + Ready gap test TIC-P2P-T001a
		t1 = frappe.get_all("Intel Acceptance Test", filters={"process_map": self.map, "gap": el["name"]}, fields=["name", "test_id"])[0]
		t2 = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": req["name"], "title": "Budget code saved", "status": "Ready", "expected_chain": ["Purchase Order", "Purchase Receipt"], "scenario": SCENARIO.format("Budget code saved", "saves it", "the budget code is stored")})
		t3 = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": req["name"], "title": "Draft", "scenario": SCENARIO.format("Draft", "x", "y")}) if draft_extra else None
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
		self.assertRaises(frappe.ValidationError, self.as_user, OWNER, api.accept_exception, name, "TIC-P2P-T001b", "Ship it")  # never on P1 / P2
		self.as_user(TESTER, api.record_result, name, "TIC-P2P-T001b", "Fail", "", "DEF-3", "P3")
		self.assertRaisesRegex(frappe.ValidationError, "without an exception accepted", self.as_user, OWNER, api.sign_run, name)
		self.assertRaises(frappe.PermissionError, self.as_user, TESTER, api.accept_exception, name, "TIC-P2P-T001b", "Fine")
		self.as_user(OWNER, api.accept_exception, name, "TIC-P2P-T001b", "Cosmetic: label wording, fixed after go-live")
		signed = self.as_user(OWNER, api.sign_run, name)
		self.assertEqual(signed["status"], "Signed")
		self.assertEqual(signed["results_hash"], uat.run_hash(frappe.get_doc(uat.RUN, name)))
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


class TestUatFixes(UatTestCase):
	def test_stale_b_blocks_start_and_sign(self):
		d = self.ready_design()
		run = self.new_run()
		self.tick_manual(run)
		extra = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": d["req"]["name"], "title": "Added after B", "status": "Ready", "scenario": SCENARIO.format("Added after B", "saves it", "the PO is saved")})
		with self.assertRaisesRegex(frappe.ValidationError, "Stage B changed since it was signed"):
			api.start_run(run["name"], {"*": TESTER})
		api.retire_test(extra["name"])  # back to what B signed
		started = api.start_run(run["name"], {"*": TESTER})
		for t in ("TIC-P2P-T001a", "TIC-P2P-T001b"):
			self.as_user(TESTER, api.record_result, started["name"], t, "Pass")
		late = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": d["req"]["name"], "title": "Later still", "status": "Ready", "scenario": SCENARIO.format("Later still", "saves it", "the PO is saved")})
		from flowlane.intel.acceptance import completeness

		found = [f for f in completeness.check(completeness.collect(self.map, customisations=False)) if f.code == "TEST_WITHOUT_RESULT"]
		self.assertEqual([(f.ref, f.message) for f in found], [(late["test_id"], f"{late['test_id']} is not in {started['run_id']}")])
		self.assertRaisesRegex(frappe.ValidationError, "Stage B changed since it was signed", self.as_user, OWNER, api.sign_run, started["name"])
		self.assertIn("Stage B changed since it was signed (requirements or tests): re-sign B first", api.get_run(started["name"])["exit_findings"])

	def test_nothing_to_build_does_not_block_entry(self):
		self.signed("A")
		req, el = self.register()
		setting = api.save_gap_element({"requirement": req["name"], "title": "Turn on Maintain same rate", "fix_type": "S1"})
		self.cover(setting)
		frappe.set_user(SENIOR)
		api.approve_gap(setting["gap_id"], "Approve")
		frappe.set_user("Administrator")
		api.save_gap_element({"name": el["name"], "status": "Built"})
		artefacts.link(el["gap_id"], "Other", "Other", "Budget code spec")
		self.signed("B")
		run = self.new_run()
		doc = frappe.get_doc(uat.RUN, run["name"])
		uat.evaluate_criteria(doc)
		gaps = next(c for c in doc.criteria if c.auto_key == "gaps_built")
		self.assertEqual((gaps.met, gaps.evidence), (1, "Met"))  # the S1 element has no artefact and is not Built

	def test_owner_and_testers_separated(self):
		self.ready_design()
		run = self.new_run()
		self.tick_manual(run)
		self.assertRaisesRegex(frappe.ValidationError, "cannot also be a tester", api.start_run, run["name"], {"*": OWNER})
		self.assertRaisesRegex(frappe.ValidationError, "Name a tester", api.start_run, run["name"], {})
		started = api.start_run(run["name"], {"*": TESTER})
		self.assertRaises(frappe.PermissionError, api.save_run, {"name": started["name"], "business_owner": OTHER})
		self.assertRaises(frappe.PermissionError, api.save_run, {"name": started["name"], "window_to": "2026-12-31"})
		doc = frappe.get_doc(uat.RUN, started["name"])
		doc.process_map = frappe.db.get_value("Flowlane Process Map", {"name": ["!=", self.map]}, "name")
		self.assertRaises(frappe.PermissionError, doc.save)
		both = "intel-uat-both-t@example.com"
		make_user(both, "Intel Approver")
		frappe.get_doc("User", both).add_roles("Intel Consultant")
		self.assertRaisesRegex(frappe.ValidationError, "implementation team", self.new_run, business_owner=both)

	def test_results_hash_binds_and_detects_edits(self):
		_, run = self.started()
		name = run["name"]
		for t in ("TIC-P2P-T001a", "TIC-P2P-T001b"):
			self.as_user(TESTER, api.record_result, name, t, "Pass")
		signed = self.as_user(OWNER, api.sign_run, name)
		doc = frappe.get_doc(uat.RUN, name)
		self.assertTrue(uat.intact(doc))
		self.assertTrue(api.get_run(name)["intact"])
		rows = [r.as_dict() for r in doc.results]
		self.assertNotEqual(uat.results_hash("OTHER-UAT1", "a", "b", rows), signed["results_hash"])  # bound to the run
		self.assertNotEqual(uat.results_hash(doc.run_id, "a", "b", [{**rows[0], "tester": OTHER}, rows[1]]), uat.results_hash(doc.run_id, "a", "b", rows))
		frappe.db.set_value("Intel UAT Result", rows[0]["name"], "tested_on", "2026-01-01")  # behind the controller's back
		self.assertFalse(api.get_run(name)["intact"])
		self.assertEqual(uat.verify_signed_runs(self.map), [name])
		self.assertRaises(frappe.ValidationError, self.as_user, TESTER, api.record_result, name, "TIC-P2P-T001a", "Pass")
		self.assertRaises(frappe.ValidationError, api.reopen_run, name, "")
		reopened = self.as_user(OWNER, api.reopen_run, name, "Re-test T001a: date was wrong")
		self.assertEqual((reopened["status"], reopened["results_hash"], reopened["signed_on"]), ("Completed", None, None))
		self.as_user(TESTER, api.record_result, name, "TIC-P2P-T001a", "Pass")
		again = self.as_user(OWNER, api.sign_run, name)
		self.assertTrue(uat.intact(frappe.get_doc(uat.RUN, name)))
		self.assertEqual(again["results_hash"], signed["results_hash"])  # the same rows again: the same signature

	def test_blocked_and_p4_need_owner_exception(self):
		self.assertEqual(uat.exit_findings([{"test_id": "T1", "result": "Fail", "defect_open": 1, "defect_ref": "D", "defect_severity": "P4"}]), ["Open P3 / P4 defects or Blocked tests without an exception accepted by the business owner: T1 (D P4)"])
		blocked = {"test_id": "T2", "result": "Blocked", "defect_open": 1, "defect_ref": "D2", "defect_severity": "P1"}
		self.assertTrue(uat.exit_findings([blocked]))
		self.assertEqual(uat.exit_findings([{**blocked, "exception_note": "Env down; covered by T3", "exception_by": OWNER}]), [])
		self.assertTrue(uat.exit_findings([{**blocked, "exception_note": "tester wrote it"}]))  # not accepted by the owner
		_, run = self.started()
		self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail", "Label", "DEF-7", "P4")
		self.as_user(OWNER, api.accept_exception, run["name"], "TIC-P2P-T001a", "Label only")
		row = self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail", None, None, "P2")  # severity raised
		self.assertEqual((row["exception_note"], row["exception_by"], row["defect_ref"]), (None, None, "DEF-7"))
		row = self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail", "", None, None)  # cleared evidence
		self.assertIsNone(row["evidence"])
		doc = frappe.get_doc(uat.RUN, run["name"])
		doc.results[0].exception_note = "tester's own note"
		frappe.set_user(TESTER)
		try:
			self.assertRaises(frappe.PermissionError, doc.save, ignore_permissions=True)
		finally:
			frappe.set_user("Administrator")

	def test_criteria_checked_by_is_server_side(self):
		run = self.new_run()
		doc = frappe.get_doc(uat.RUN, run["name"])
		rows = [c.as_dict() for c in doc.criteria]
		manual = next(r for r in rows if not r["auto_key"])
		manual["checked_by"] = OWNER  # forged, unchanged tick
		api.save_run({"name": run["name"], "criteria": rows})
		self.assertIsNone(frappe.db.get_value("Intel UAT Criterion", manual["name"], "checked_by"))
		manual["auto_key"] = "always_met"
		self.assertRaises(frappe.ValidationError, api.save_run, {"name": run["name"], "criteria": rows})
		self.assertRaisesRegex(frappe.ValidationError, "Unknown automatic criterion", api.save_run, {"process_map": self.map, "title": "x", "business_owner": OWNER, "criteria": [{"kind": "Entry", "auto_key": "always_met", "text": "Fake"}]})

	def test_audit_endpoints_builder_only(self):
		_, run = self.started()
		make_user(ANALYST, "Process Analyst")
		frappe.set_user(ANALYST)
		try:
			for fn, args in ((api.untagged_customisations, (self.map,)), (api.list_artefacts, (self.map,)), (api.find_evidence, (run["name"], "TIC-P2P-T001b")), (api.download_trace_csv, (self.map,)), (api.get_trace, (self.map,))):
				self.assertRaises(frappe.PermissionError, fn, *args)
			self.assertTrue(all(t["expected_chain"] == [] and t["status"] != "Draft" for t in api.list_tests(self.map)["tests"]))
		finally:
			frappe.set_user("Administrator")


def _mining_state() -> dict:
	return {dt: frappe.db.sql(f"select count(*), max(modified) from `tab{dt}`")[0] for dt in ("Intel Case", "Intel Doc Link", "Intel Exception")}


class TestUatRound2(UatTestCase):
	def test_administrator_is_never_business_owner(self):
		self.ready_design()
		self.assertRaisesRegex(frappe.ValidationError, "Administrator cannot be the business owner", self.new_run, business_owner="Administrator")

	def test_new_defect_ref_drops_exception(self):
		_, run = self.started()
		self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail", "Label", "DEF-7", "P3")
		self.as_user(OWNER, api.accept_exception, run["name"], "TIC-P2P-T001a", "Label only")
		row = self.as_user(TESTER, api.record_result, run["name"], "TIC-P2P-T001a", "Fail", None, "DEF-8", None)  # another defect
		self.assertEqual((row["exception_note"], row["exception_by"], row["defect_severity"]), (None, None, "P3"))

	def signed_run(self) -> tuple[str, dict]:
		_, run = self.started()
		for t in ("TIC-P2P-T001a", "TIC-P2P-T001b"):
			self.as_user(TESTER, api.record_result, run["name"], t, "Pass", f"{t} as expected")
		return run["name"], self.as_user(OWNER, api.sign_run, run["name"])

	def test_hash_v2_binds_evidence_and_manual_criteria(self):
		name, signed = self.signed_run()
		doc = frappe.get_doc(uat.RUN, name)
		self.assertEqual(doc.hash_version, uat.HASH_VERSION)
		self.assertTrue(uat.intact(doc))
		row = doc.results[0]
		frappe.db.set_value("Intel UAT Result", row.name, "evidence", "rewritten after sign-off")
		self.assertFalse(uat.intact(frappe.get_doc(uat.RUN, name)))
		frappe.db.set_value("Intel UAT Result", row.name, "evidence", row.evidence)
		manual = next(c for c in doc.criteria if not c.auto_key)
		frappe.db.set_value("Intel UAT Criterion", manual.name, "text", "softened criterion")
		self.assertFalse(uat.intact(frappe.get_doc(uat.RUN, name)))
		frappe.db.set_value("Intel UAT Criterion", manual.name, "text", manual.text)
		self.assertTrue(uat.intact(frappe.get_doc(uat.RUN, name)))
		# a signature made before R125 has no version: it is checked with the v1 formula, which leaves evidence out
		frappe.db.set_value(uat.RUN, name, {"hash_version": 0, "results_hash": uat.run_hash(doc, 1)})
		self.assertTrue(uat.intact(frappe.get_doc(uat.RUN, name)))
		frappe.db.set_value("Intel UAT Result", row.name, "evidence", "not in v1")
		self.assertTrue(uat.intact(frappe.get_doc(uat.RUN, name)))
		frappe.db.set_value("Intel UAT Result", row.name, "tested_on", "2026-01-01")
		self.assertEqual(uat.verify_signed_runs(self.map), [name])

	def test_reopen_keeps_full_hash_and_reason(self):
		name, signed = self.signed_run()
		reopened = self.as_user(OWNER, api.reopen_run, name, "Evidence of T001a was incomplete")
		doc = frappe.get_doc(uat.RUN, name)
		self.assertFalse(doc.hash_version)
		self.assertIn(signed["results_hash"], doc.reopen_log)
		self.assertIn("Evidence of T001a was incomplete", doc.reopen_log)
		self.assertIn(OWNER, doc.reopen_log)
		self.assertEqual(reopened["status"], "Completed")
		doc.reopen_log = ""
		self.assertRaises(frappe.PermissionError, doc.save)  # server-only: nobody edits the log
		self.as_user(OWNER, api.sign_run, name)
		self.as_user(OWNER, api.reopen_run, name, "Second look")
		self.assertEqual(len(frappe.db.get_value(uat.RUN, name, "reopen_log").splitlines()), 2)
