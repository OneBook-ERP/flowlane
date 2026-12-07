from unittest import mock

import frappe

from flowlane.intel.api import design as design_api
from flowlane.intel.api import register as api
from flowlane.intel.design.clone import clone_design
from flowlane.intel.design.testing import TEST_COMPANY_2, IntelDesignTestCase
from flowlane.intel.register.testing import set_client_codes
from flowlane.intel.signoff.test_pack import make_user

SENIOR = "intel-senior-t@example.com"
CONSULTANT = "intel-reg-consultant-t@example.com"
ANALYST = "intel-reg-analyst-t@example.com"


def make_register_users() -> None:
	make_user(CONSULTANT, "Intel Consultant")
	make_user(SENIOR, "Intel Consultant")
	frappe.get_doc("User", SENIOR).add_roles("Intel Senior Consultant")
	make_user(ANALYST, "Process Analyst")


class RegisterTestCase(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		set_client_codes()
		make_register_users()
		self.map = self.make_design()
		self.po = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Order"})

	def req(self, story="As a buyer I want a budget code on the PO so that capex is traceable", map=None, **values):
		return api.save_requirement({"process_map": map or self.map, "map_step": self.po, "story": story, "moscow": "Must", "disposition": "Gap", **values})

	def element(self, requirement, fix_type="C3", **values):
		return api.save_gap_element({"requirement": requirement, "title": "Budget code on the PO", "fix_type": fix_type, **values})


class TestRequirement(RegisterTestCase):
	def test_ids_never_reused_rejected_kept(self):
		r1, r2 = self.req(), self.req()
		self.assertRegex(r1["req_id"], r"^TIC-P2P-R\d{3}$")
		self.assertEqual(r2["seq"], r1["seq"] + 1)
		self.assertEqual((r1["name"], r1["client_code"], r1["cycle"], r1["company"], r1["step_code"]), (r1["req_id"], "TIC", "P2P", "_Test Intel Co", "P2P.04.01"))
		self.assertRaisesRegex(frappe.ValidationError, "why", api.reject_requirement, r2["name"], "")
		rejected = api.reject_requirement(r2["name"], "Naming series covers it")
		self.assertEqual(rejected["disposition"], "Rejected")
		with self.assertRaisesRegex(frappe.ValidationError, "never deleted"):
			frappe.delete_doc("Intel Requirement", r2["name"], force=True)
		r3 = self.req()
		self.assertEqual(r3["seq"], r1["seq"] + 2)
		g1 = self.element(r1["name"])
		self.assertEqual(g1["gap_id"], f"{r1['name']}-G1")
		api.withdraw_gap_element(g1["name"])
		self.assertEqual(frappe.db.get_value("Intel Gap", g1["name"], "status"), "Withdrawn")
		self.assertRaisesRegex(frappe.ValidationError, "withdraw", design_api.delete_gap, g1["name"])
		self.assertEqual(self.element(r1["name"])["gap_id"], f"{r1['name']}-G2")
		# codes are per company; a used code is locked
		other = clone_design(self.map, TEST_COMPANY_2)
		cloned = frappe.get_all("Intel Requirement", filters={"process_map": other}, fields=["req_id", "disposition"], order_by="seq asc")
		self.assertEqual(len(cloned), 3)
		self.assertTrue(all(r.req_id.startswith("TIC2-P2P-R") for r in cloned))
		self.assertEqual(frappe.db.count("Intel Gap", {"process_map": other, "status": "Withdrawn"}), 0)
		self.assertRaisesRegex(frappe.ValidationError, "cannot be changed", set_client_codes, {"_Test Intel Co": "TICX"})

	def test_t3_needs_must_reason_and_senior(self):
		r = self.req(moscow="Should", business_reason="")
		g = self.element(r["name"], "X3", size="L")
		self.assertEqual((g["tier"], g["gap_type"], g["approval_status"]), ("T3", "Custom DocType", "Proposed"))
		frappe.set_user(CONSULTANT)
		self.assertRaises(frappe.PermissionError, api.approve_gap, g["gap_id"], "Approve")
		frappe.set_user(SENIOR)
		self.assertRaisesRegex(frappe.ValidationError, "Must", api.approve_gap, g["gap_id"], "Approve")
		frappe.set_user("Administrator")
		api.save_requirement({"name": r["name"], "moscow": "Must"})
		frappe.set_user(SENIOR)
		self.assertRaisesRegex(frappe.ValidationError, "business reason", api.approve_gap, g["gap_id"], "Approve")
		frappe.set_user("Administrator")
		api.save_requirement({"name": r["name"], "business_reason": "Capex must not bypass the budget"})  # requirement's reason counts
		frappe.set_user(SENIOR)
		self.assertEqual(api.approve_gap(g["gap_id"], "Approve", "ok")["approval_status"], "Approved")
		self.assertEqual(frappe.db.get_value("Intel Gap", g["name"], "approved_by"), SENIOR)
		frappe.set_user("Administrator")
		# D2 at T2 needs no Must; at T3 it does
		low = self.req(moscow="Could")
		d2 = self.element(low["name"], "D2", tier="T2")
		frappe.set_user(SENIOR)
		self.assertEqual(api.approve_gap(d2["gap_id"], "Approve")["approval_status"], "Approved")
		frappe.set_user("Administrator")
		self.assertRaisesRegex(frappe.ValidationError, "tier", self.element, low["name"], "C3", tier="T3")
		d2t3 = self.element(low["name"], "D2", tier="T3", business_reason="Legacy ledger")
		frappe.set_user(SENIOR)
		self.assertRaisesRegex(frappe.ValidationError, "Must", api.approve_gap, d2t3["gap_id"], "Approve")
		self.assertEqual(api.approve_gap(d2t3["gap_id"], "Return", "make it Must or drop it")["approval_status"], "Returned")

	def test_approval_reset_on_change(self):
		r = self.req()
		g = self.element(r["name"], "C3", size="S")
		frappe.set_user(SENIOR)
		api.approve_gap(g["gap_id"], "Approve")
		frappe.set_user("Administrator")
		for field, value in (("size", "XS"), ("fix_type", "C2"), ("business_reason", "New reason"), ("tier", "T2")):
			fix = "C7" if field == "tier" else None
			if fix:
				api.save_gap_element({"name": g["name"], "fix_type": "C7", "tier": "T1"})
				frappe.set_user(SENIOR)
				api.approve_gap(g["gap_id"], "Approve")
				frappe.set_user("Administrator")
			self.assertEqual(frappe.db.get_value("Intel Gap", g["name"], "approval_status"), "Approved", field)
			api.save_gap_element({"name": g["name"], field: value})
			row = frappe.db.get_value("Intel Gap", g["name"], ["approval_status", "approved_by"], as_dict=True)
			self.assertEqual((row.approval_status, row.approved_by), ("Proposed", None), field)
			frappe.set_user(SENIOR)
			api.approve_gap(g["gap_id"], "Approve")
			frappe.set_user("Administrator")
		# builder-only edits keep the approval
		api.save_gap_element({"name": g["name"], "design_notes": "hook on validate", "status": "Built"})
		self.assertEqual(frappe.db.get_value("Intel Gap", g["name"], "approval_status"), "Approved")

	def test_gap_element_syncs_step_and_legacy_type(self):
		r = self.req()
		expected = {"C3": "Custom Field", "C6": "Print Format", "X3": "Custom DocType", "C4": "Workflow", "C7": "Report", "C5": "Notification", "I1": "Integration", "I2": "Integration", "X2": "Other", "M1": "Other"}
		for code, gap_type in expected.items():
			g = self.element(r["name"], code, title="")
			self.assertEqual((g["gap_type"], g["map_step"], g["legacy"], g["acceptance_test"]), (gap_type, self.po, 0, None), code)
			self.assertTrue(g["title"].startswith("As a buyer"))
		pi = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Invoice"})
		api.save_requirement({"name": r["name"], "map_step": pi})
		self.assertEqual(set(frappe.get_all("Intel Gap", filters={"requirement": r["name"]}, pluck="map_step")), {pi})
		self.assertEqual(frappe.db.get_value("Intel Requirement", r["name"], ["step_code", "lane"]), ("P2P.06.01", frappe.db.get_value("Flowlane Map Step", pi, "lane_role")))
		# a row without a requirement is a legacy gap and still needs its acceptance text
		self.assertRaisesRegex(frappe.ValidationError, "Acceptance", design_api.save_gap, {"process_map": self.map, "map_step": self.po, "gap_type": "Other", "title": "x"})
		legacy = design_api.save_gap({"process_map": self.map, "map_step": self.po, "gap_type": "Other", "title": "x", "acceptance_test": "y"})
		self.assertEqual(legacy["legacy"], 1)
		design_api.delete_gap(legacy["name"])  # no gap_id: may be deleted as before

	def test_draft_from_site_uses_step_card(self):
		items = [{"key": "f:custom_intel_probe", "kind": "Custom Field", "label": "custom_intel_probe", "origin": "Configured"}]
		with mock.patch.object(api, "_customisations", side_effect=lambda dt: items if dt == "Material Request" else []):
			proposals = api.draft_from_site(self.map)
		self.assertEqual(len(proposals), 1)
		p = proposals[0]
		self.assertEqual((p["step_code"], p["disposition"], p["fix_type"], p["tier"], p["need"]), ("P2P.01.01", "Config", "C3", "T1", "new_field"))
		self.assertEqual(p["evidence_keys"], ["f:custom_intel_probe"])
		self.assertEqual(frappe.db.count("Intel Requirement", {"process_map": self.map}), 0)  # never saved
		# the element form's proposal resolves evidence by key from the step card
		r = self.req(map_step=frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Material Request"}))
		with mock.patch.object(api, "_customisations", return_value=items):
			self.assertEqual(api.propose(r["name"], ["alert"], ["f:custom_intel_probe"])["code"], "C5")
			g = api.save_gap_element({"requirement": r["name"], "title": "probe", "fix_type": "C3", "needs": ["new_field"], "evidence_keys": ["f:custom_intel_probe"]})
		self.assertEqual(g["proposed_fix_type"], "C3")
		self.assertIn("Custom Field custom_intel_probe → new_field", g["proposal_basis"])

	def test_register_api_permissions(self):
		r = self.req()
		frappe.set_user(ANALYST)
		data = api.list_register(self.map)
		self.assertEqual([row["req_id"] for row in data["rows"]], [r["req_id"]])
		self.assertFalse(data["can_write"])
		self.assertFalse(data["can_approve"])
		self.assertEqual(len(data["fix_types"]), 18)
		self.assertRaises(frappe.PermissionError, api.save_requirement, {"process_map": self.map, "story": "x"})
		self.assertRaises(frappe.PermissionError, api.reject_requirement, r["name"], "no")
		self.assertRaises(frappe.PermissionError, api.withdraw_gap_element, "x")
		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, api.list_register, self.map)
		frappe.set_user(CONSULTANT)
		saved = api.save_requirement({"name": r["name"], "req_id": "HACK-1", "story": "As a buyer I want x so that y"})
		self.assertEqual(saved["req_id"], r["req_id"])  # read-only fields are ignored
		g = api.save_gap_element({"requirement": r["name"], "title": "t", "fix_type": "C3", "approval_status": "Approved", "gap_id": "X"})
		self.assertEqual((g["approval_status"], g["gap_id"]), ("Proposed", f"{r['name']}-G1"))
		self.assertTrue(api.list_register(self.map)["can_write"])
