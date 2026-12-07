import json

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.acceptance import artefacts
from flowlane.intel.api import register as api
from flowlane.intel.demo import acceptance_demo as demo
from flowlane.intel.demo.register_demo import TRADING


class TestAcceptanceDemoTeardown(IntegrationTestCase):
	"""Teardown deletes exactly the manifest (R122): never a look-alike made by someone else, never a legacy test."""

	def setUp(self):
		self.map = frappe.db.get_value("Flowlane Process Map", {"intel_cycle": "P2P", "intel_company": TRADING, "intel_role": ["is", "set"], "intel_archived": 0}, "name")
		if not self.map or not frappe.db.exists("Intel Requirement", {"req_id": "DTC-P2P-R003"}):
			self.skipTest("the register demo is not loaded on this site")
		frappe.set_user("Administrator")
		self.owner = demo.user_email(demo.OWNER)
		if "Intel Approver" not in frappe.get_roles(self.owner):
			frappe.get_doc("User", self.owner).add_roles("Intel Approver")

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_cache(user=self.owner)  # the role cache must not outlive the rollback
		frappe.defaults._clear_cache("__default")

	def make(self, title: str, gap: str, test_title: str = "PO from an approved material request") -> tuple[dict, dict, str]:
		req = frappe.db.get_value("Intel Requirement", {"req_id": "DTC-P2P-R003"})
		test = api.save_test({"process_map": self.map, "kind": "Requirement", "requirement": req, "title": test_title, "scenario": f"Scenario: {test_title}\nGiven a PO\nWhen it is saved\nThen it is kept"})
		art = artefacts.link(gap, "Other", "Other", f"{title} spec")
		run = api.save_run({"process_map": self.map, "title": title, "business_owner": self.owner})["name"]
		return test, art, run

	def test_teardown_deletes_only_the_manifest(self):
		mine = self.make(demo.P2P_RUN, "DTC-P2P-R005-G1")  # the demo's own records ...
		theirs = self.make(demo.P2P_RUN, "DTC-P2P-R006-G1")  # ... and look-alikes a consultant made, same titles
		legacy = frappe.db.get_value("Intel Acceptance Test", {"process_map": self.map, "test_id": "DTC-P2P-T001a"}, ["name", "status"], as_dict=True)
		frappe.db.set_default(demo.MANIFEST, json.dumps({"tests": [mine[0]["name"], legacy.name], "artefacts": [mine[1]["name"]], "runs": [mine[2]]}))
		removed = demo.teardown(commit=False)
		self.assertEqual(removed, {"runs": 1, "artefacts": 1, "tests": 1})
		self.assertFalse(frappe.db.exists("Intel Acceptance Test", mine[0]["name"]))
		self.assertFalse(frappe.db.exists(artefacts.ARTEFACT, mine[1]["name"]))
		self.assertFalse(frappe.db.exists("Intel UAT Run", mine[2]))
		self.assertTrue(frappe.db.exists("Intel Acceptance Test", theirs[0]["name"]))
		self.assertTrue(frappe.db.exists(artefacts.ARTEFACT, theirs[1]["name"]))
		self.assertTrue(frappe.db.exists("Intel UAT Run", theirs[2]))
		self.assertEqual(frappe.db.get_value("Intel Acceptance Test", legacy.name, "status"), legacy.status)  # legacy: untouched
		self.assertEqual(demo.manifest()["tests"], [legacy.name])

	def test_teardown_skips_a_manifest_name_that_is_no_longer_the_demos(self):
		reissued = self.make("Round 7 by a consultant", "DTC-P2P-R005-G1", test_title="Consultant's own test")  # not demo titles
		frappe.db.set_default(demo.MANIFEST, json.dumps({"tests": [reissued[0]["name"]], "artefacts": [], "runs": [reissued[2]]}))
		self.assertEqual(demo.teardown(commit=False), {"runs": 0, "artefacts": 0, "tests": 0})
		self.assertTrue(frappe.db.exists("Intel UAT Run", reissued[2]))
		self.assertTrue(frappe.db.exists("Intel Acceptance Test", reissued[0]["name"]))


class TestAcceptanceDemoSigning(IntegrationTestCase):
	"""Setup never signs someone else's edits (R125)."""

	def setUp(self):
		self.map = frappe.db.get_value("Flowlane Process Map", {"intel_cycle": "P2P", "intel_company": TRADING, "intel_role": ["is", "set"], "intel_archived": 0}, "name")
		if not self.map or demo._changed_since_demo(self.map, "A") or demo._changed_since_demo(self.map, "B"):
			self.skipTest("the acceptance demo is not loaded (or not current) on this site")
		frappe.set_user("Administrator")
		self.packs = frappe.db.count(demo.PACK)

	def tearDown(self):
		frappe.db.rollback()
		frappe.defaults._clear_cache("__default")

	def test_refuses_a_design_changed_since_the_demo_signed_it(self):
		req = frappe.db.get_value("Intel Requirement", {"process_map": self.map, "req_id": "DTC-P2P-R003"}, ["name", "business_reason"], as_dict=True)
		frappe.db.set_value("Intel Requirement", req.name, "business_reason", f"{req.business_reason} (edited in the UI)")
		with self.assertRaisesRegex(frappe.ValidationError, "design changed since demo signed it: .*requirements ~1.*re-run with force_resign=True"):
			demo.setup(commit=False)
		self.assertEqual(frappe.db.count(demo.PACK), self.packs)  # nothing signed

	def test_refuses_a_pack_signed_outside_the_demo(self):
		pack = frappe.get_all(demo.PACK, filters={"process_map": self.map, "stage": "A", "status": "Signed"}, order_by="creation desc", limit=1, pluck="name")[0]
		for sig in frappe.get_all("Intel Signatory", filters={"parent": pack}, pluck="name"):
			frappe.db.set_value("Intel Signatory", sig, "designation", "Chief Financial Officer")
		self.assertRegex(demo._changed_since_demo(self.map, "A"), "signed outside the demo")
		frappe.db.set_default(demo.MANIFEST, json.dumps({**demo.manifest(), "packs": [pack]}))
		self.assertIsNone(demo._changed_since_demo(self.map, "A"))  # the demo signed it: in the manifest
