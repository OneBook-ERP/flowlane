"""Fix wave after the Plan 11 review: approval and ID guards (C1, I7), stale stage B (I1), company scoping (I2),
client wording (I3), pinned packs (I5) and the review-focus gaps (I8)."""

import json
import re

import frappe

from flowlane.intel.api import design as design_api
from flowlane.intel.api import register as api
from flowlane.intel.design.testing import TEST_COMPANY, TEST_COMPANY_2
from flowlane.intel.govern import cases
from flowlane.intel.register import document
from flowlane.intel.register.test_requirement import ANALYST, CONSULTANT, SENIOR
from flowlane.intel.signoff import pack as pk
from flowlane.intel.signoff import stages
from flowlane.intel.signoff.snapshot import build_snapshot
from flowlane.intel.signoff.test_pack import USERS
from flowlane.intel.signoff.test_stages import StageTestCase


def restrict(user: str, company: str) -> None:
	frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
	frappe.clear_cache(user=user)


class TestApprovalGuards(StageTestCase):
	def test_consultant_cannot_approve_via_classic_save(self):
		_, el = self.register(approve=False)
		frappe.set_user(CONSULTANT)
		design_api.save_gap({"name": el["name"], "approval_status": "Approved", "approved_by": SENIOR, "gap_id": "X-1", "legacy": 1})
		frappe.set_user("Administrator")
		row = frappe.db.get_value("Intel Gap", el["name"], ["approval_status", "approved_by", "gap_id", "legacy"], as_dict=True)
		self.assertEqual((row.approval_status, row.approved_by, row.gap_id, row.legacy), ("Proposed", None, el["gap_id"], 0))

	def test_rest_style_save_into_approved_refused(self):
		_, el = self.register(approve=False)
		frappe.set_user(CONSULTANT)
		doc = frappe.get_doc("Intel Gap", el["name"])
		doc.approval_status, doc.approved_by = "Approved", SENIOR
		self.assertRaises(frappe.PermissionError, doc.save)
		doc = frappe.get_doc("Intel Gap", el["name"])
		doc.approved_by = SENIOR
		self.assertRaises(frappe.PermissionError, doc.save)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Intel Gap", el["name"], "approval_status"), "Proposed")

	def test_insert_already_approved_refused(self):
		req, _ = self.register(approve=False)
		doc = frappe.get_doc({"doctype": "Intel Gap", "process_map": self.map, "requirement": req["name"], "title": "Forged", "fix_type": "C3", "approval_status": "Approved", "approved_by": SENIOR})
		self.assertRaises(frappe.PermissionError, doc.insert)

	def test_approved_element_edit_resets_and_senior_path_works(self):
		_, el = self.register()  # approved by SENIOR through approve_gap
		self.assertEqual(frappe.db.get_value("Intel Gap", el["name"], "approved_by"), SENIOR)
		doc = frappe.get_doc("Intel Gap", el["name"])
		doc.size = "S"
		doc.save()
		self.assertEqual(frappe.db.get_value("Intel Gap", el["name"], ["approval_status", "approved_by"]), ("Proposed", None))
		frappe.set_user(CONSULTANT)
		self.assertRaises(frappe.PermissionError, api.approve_gap, el["gap_id"], "Approve")

	def test_ids_and_flags_immutable(self):
		req, el = self.register(approve=False)
		other = api.save_requirement({"process_map": self.map, "story": "As a CFO I want a review so that y", "disposition": "Gap"})
		for field, value in (("gap_id", "TIC-P2P-R999-G1"), ("requirement", other["name"]), ("legacy", 1)):
			doc = frappe.get_doc("Intel Gap", el["name"])
			doc.set(field, value)
			with self.assertRaises(frappe.ValidationError, msg=field):
				doc.save()
		for field, value in (("company", TEST_COMPANY_2), ("client_code", "TIC2"), ("seq", 99), ("cycle", "O2C")):
			doc = frappe.get_doc("Intel Requirement", req["name"])
			doc.set(field, value)
			with self.assertRaises(frappe.ValidationError, msg=field):
				doc.save()

	def test_withdrawn_stays_and_reject_withdraws(self):
		req, el = self.register(approve=False)
		api.withdraw_gap_element(el["name"])
		self.assertRaises(frappe.ValidationError, api.save_gap_element, {"name": el["name"], "status": "Open"})
		req2 = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want a capex flag so that y", "disposition": "Gap"})
		el2 = api.save_gap_element({"requirement": req2["name"], "title": "Capex flag", "fix_type": "C3"})
		api.reject_requirement(req2["name"], "Out of budget")
		self.assertEqual(frappe.db.get_value("Intel Gap", el2["name"], "status"), "Withdrawn")
		self.assertRaises(frappe.ValidationError, api.save_requirement, {"process_map": self.map, "story": "As a x I want y so that z", "source": "Migrated"})

	def test_edit_keeps_evidence_basis(self):
		req, _ = self.register(approve=False)
		el = api.save_gap_element({"requirement": req["name"], "title": "Rule", "needs": ["validation"]})
		basis = frappe.db.get_value("Intel Gap", el["name"], ["proposed_fix_type", "proposal_basis"])
		api.save_gap_element({"name": el["name"], "title": "Rule renamed", "needs": ["validation"]})
		self.assertEqual(frappe.db.get_value("Intel Gap", el["name"], ["proposed_fix_type", "proposal_basis"]), basis)


class TestStaleStageB(StageTestCase):
	def test_b_in_review_withdrawn_when_new_a_signed(self):
		a1 = self.signed("A")
		self.register()
		b = self.submit_stage("B")
		frappe.get_doc({"doctype": "Intel Scope Item", "process_map": self.map, "kind": "Out of scope", "text": "Imports"}).insert()
		row = next(r for r in frappe.get_doc(pk.PACK, b).signatories if r.status == "Pending")
		frappe.set_user(row.user)
		self.assertRaisesRegex(frappe.ValidationError, "submit B on the current A", pk.act, b, row.scope, "Approve")
		frappe.set_user("Administrator")
		a2 = self.signed("A")
		self.assertEqual(frappe.db.get_value(pk.PACK, a1, "status"), "Superseded")
		self.assertEqual(frappe.db.get_value(pk.PACK, b, "status"), "Withdrawn")
		self.assertEqual(stages.current_a_pack(self.map), a2)

	def test_signed_b_superseded_by_new_a_and_not_current(self):
		self.signed("A")
		self.register()
		b1 = self.signed("B")
		self.assertEqual(document.document_model(self.map, "client")["meta"]["pack_b"]["name"], b1)
		frappe.get_doc({"doctype": "Intel Scope Item", "process_map": self.map, "kind": "Out of scope", "text": "Imports"}).insert()
		self.signed("A")
		self.assertEqual(frappe.db.get_value(pk.PACK, b1, "status"), "Superseded")
		self.assertIsNone(document.document_model(self.map, "client")["meta"]["pack_b"])
		self.assertEqual(frappe.db.get_value(pk.PACK, self.signed("B"), "previous_pack"), b1)

	def test_t3_rechecked_at_b_after_downgrade(self):
		self.signed("A")
		req = api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want a portal so that y", "moscow": "Must", "disposition": "Gap", "business_reason": "Top suppliers"})
		el = api.save_gap_element({"requirement": req["name"], "title": "Supplier portal", "fix_type": "I2"})
		self.cover(el)
		frappe.set_user(SENIOR)
		api.approve_gap(el["gap_id"], "Approve")
		frappe.set_user("Administrator")
		self.assertEqual(stages.stage_b_blockers(self.map), [])
		api.save_requirement({"name": req["name"], "moscow": "Should"})
		self.assertIn(f"{el['gap_id']} is T3: the requirement must be Must", stages.stage_b_blockers(self.map))
		api.save_requirement({"name": req["name"], "moscow": "Must", "business_reason": ""})
		self.assertIn(f"{el['gap_id']} is T3: name the business reason", stages.stage_b_blockers(self.map))
		self.assertRaisesRegex(frappe.ValidationError, "is T3", self.submit_stage, "B")

	def test_b_never_in_force_even_when_latest(self):
		a = self.signed("A")
		self.register()
		b = self.signed("B")
		frappe.db.set_value(pk.PACK, a, "effective_from", frappe.utils.add_days(frappe.utils.now_datetime(), -2))
		frappe.db.set_value(pk.PACK, b, "effective_from", frappe.utils.add_days(frappe.utils.now_datetime(), -1))
		self.assertEqual(cases.pack_in_force("P2P", TEST_COMPANY, frappe.utils.now_datetime()), a)

	def test_unfiled_gap_blocks_b(self):
		self.signed("A")
		self.register()
		design_api.save_gap({"process_map": self.map, "map_step": self.po, "gap_type": "Other", "title": "Loose gap", "acceptance_test": "x"})
		self.assertIn("Gaps not filed under a requirement: Loose gap", stages.stage_b_blockers(self.map))


class TestScopedDocument(StageTestCase):
	def test_company_scoping(self):
		self.register(approve=False)
		a = self.signed("A")
		restrict(ANALYST, TEST_COMPANY_2)
		restrict(SENIOR, TEST_COMPANY_2)
		frappe.set_user(ANALYST)
		self.assertRaises(frappe.PermissionError, api.get_document, self.map, "client", a)
		self.assertRaises(frappe.PermissionError, api.get_document, self.map, "client")
		self.assertRaises(frappe.PermissionError, api.download_document_pdf, self.map, a)
		self.assertRaises(frappe.PermissionError, api.list_register, self.map)
		frappe.set_user(SENIOR)
		el = frappe.db.get_value("Intel Gap", {"process_map": self.map, "requirement": ["is", "set"]}, "gap_id")
		self.assertRaises(frappe.PermissionError, api.approve_gap, el, "Approve")
		frappe.set_user(USERS["a"])  # an unrestricted approver still reads it
		self.assertEqual(api.get_document(self.map, "client", a)["meta"]["pack_a"]["name"], a)


class TestClientWording(StageTestCase):
	DOTTED = re.compile(r"\b[a-z_]+\.[a-z_]+\.[a-z_]+")

	def test_client_step_cards_in_business_language(self):
		self.register()
		for model in (document.document_model(self.map, "client"), document.document_model(self.map, "client", self.signed("A"))):
			cards = next(s for s in model["sections"] if s["key"] == "step_cards")["content"]
			text = _strings(cards["steps"])
			self.assertNotIn("{", text)  # no raw JSON
			self.assertIsNone(self.DOTTED.search(text))  # no python dotted paths
			po = next(s for s in cards["steps"] if s["name"] == "Purchase Order")
			self.assertIn("Fields to fill", [g["title"] for g in po["groups"]])
			self.assertTrue(all(i["tag"] in ("Standard", "Configured", "Custom") for g in po["groups"] for i in g["items"]))
			self.assertNotIn("items", po)
		builder = next(s for s in document.document_model(self.map, "builder")["sections"] if s["key"] == "step_cards")["content"]
		self.assertIn("items", builder["steps"][0])


def _strings(obj) -> str:
	"""Every string value in the model, joined: what a reader sees (keys excluded)."""
	if isinstance(obj, dict):
		return " ".join(_strings(v) for v in obj.values())
	if isinstance(obj, list):
		return " ".join(_strings(v) for v in obj)
	return str(obj) if isinstance(obj, str) else ""


class TestPinnedStatus(StageTestCase):
	def test_unsigned_pack_reads_as_draft(self):
		a = self.submit_stage("A")
		model = document.document_model(self.map, "client", a)
		self.assertTrue(model["meta"]["draft"])
		self.assertTrue(any("not signed" in n for n in model["meta"]["notes"]))
		from flowlane.intel.signoff.pdf import _document_html

		self.assertIn("DRAFT", _document_html(model))
		self.approve_all(a)
		self.assertFalse(document.document_model(self.map, "client", a)["meta"]["draft"])

	def test_full_pack_shows_its_signed_gaps(self):
		design_api.save_gap({"process_map": self.map, "map_step": self.po, "gap_type": "Custom Field", "title": "Capex flag", "acceptance_test": "Given a capex PO"})
		a = self.signed("A")
		snap = build_snapshot(self.map, schema=2)  # a pack from before the two-step split
		frappe.db.set_value(pk.PACK, a, {"stage": "Full", "snapshot": json.dumps(snap)})
		register = next(s for s in document.document_model(self.map, "client", a)["sections"] if s["key"] == "register")["content"]
		self.assertEqual([(g["title"], g["gap_type"], g["acceptance_test"]) for g in register["gaps"]], [("Capex flag", "Custom Field", "Given a capex PO")])


class TestRegisterMinors(StageTestCase):
	"""Plan 11 re-review Minors 1, 2 and 7."""

	def test_insert_cannot_forge_gap_id_or_legacy(self):
		req, el = self.register(approve=False)
		doc = frappe.get_doc({"doctype": "Intel Gap", "process_map": self.map, "requirement": req["name"], "title": "Forged", "fix_type": "C3", "gap_id": "TIC-P2P-R999-G7", "legacy": 1})
		doc.insert()
		self.assertEqual((doc.gap_id, doc.legacy), (f"{req['name']}-G2", 0))
		self.assertEqual(el["gap_id"], f"{req['name']}-G1")

	def test_requirement_gap_counter_not_writable(self):
		req, _ = self.register(approve=False)
		doc = frappe.get_doc("Intel Requirement", req["name"])
		api.save_gap_element({"requirement": req["name"], "title": "Second", "fix_type": "C3"})  # counter moves in the DB
		doc.last_gap_no = 0
		doc.story = doc.story + " (edited)"
		doc.save()
		self.assertEqual(frappe.db.get_value("Intel Requirement", req["name"], "last_gap_no"), 2)
		forged = frappe.get_doc({"doctype": "Intel Requirement", "process_map": self.map, "story": "As a x I want y so that z", "last_gap_no": 7}).insert()
		self.assertEqual(forged.last_gap_no, 0)

	def test_approve_by_document_name_is_scoped(self):
		_, el = self.register(approve=False)
		restrict(SENIOR, TEST_COMPANY_2)
		frappe.set_user(SENIOR)
		self.assertRaises(frappe.PermissionError, api.approve_gap, el["name"], "Approve")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Intel Gap", el["name"], "approval_status"), "Proposed")

	def test_client_rule_events_in_business_words(self):
		card = {
			"rules": [
				{"message": "Budget exceeded", "events": ["before_submit", "validate"], "origin": "Standard"},
				{"message": "Capex needs a code", "events": ["Before Submit"], "origin": "Configured"},
			],
			"notifications": [{"name": "Capex PO raised", "event": "Submit", "origin": "Configured"}],
		}
		lines = [i["text"] for g in document.client_card(card)["groups"] for i in g["items"]]
		self.assertIn("Budget exceeded (when submitting, when saving)", lines)
		self.assertIn("Capex needs a code (when submitting)", lines)
		self.assertIn("Notification: Capex PO raised (when submitted)", lines)
		self.assertFalse([t for t in lines if re.search(r"\(on |_", t)])
