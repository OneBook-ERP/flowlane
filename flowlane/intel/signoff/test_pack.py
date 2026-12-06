import json

import frappe

from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff import pack as pk
from flowlane.intel.signoff.snapshot import lane_hashes, build_snapshot

USERS = {k: f"intel-sig-{k}@example.com" for k in ("a", "b", "c", "d")}
CONSULTANT = "intel-consultant-t@example.com"


def make_user(email: str, role: str) -> None:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0, "roles": [{"role": role}]}
		).insert(ignore_permissions=True)


def delete_packs() -> None:
	frappe.flags.intel_pack_write = True
	for name in frappe.get_all(pk.PACK, filters={"company": ["like", "_Test Intel Co%"]}, pluck="name"):
		frappe.delete_doc(pk.PACK, name, force=True, ignore_permissions=True)
	frappe.flags.intel_pack_write = None


class PackTestCase(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		delete_packs()
		for email in USERS.values():
			make_user(email, "Intel Approver")
		make_user(CONSULTANT, "Intel Consultant")
		frappe.db.commit()
		self.addCleanup(self.cleanup_packs)
		self.map = self.make_design()

	def cleanup_packs(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		delete_packs()
		for email in (*USERS.values(), CONSULTANT):
			frappe.delete_doc("User", email, force=True, ignore_permissions=True)
		frappe.db.commit()

	def signatories(self, map: str | None = None) -> list[dict]:
		scopes = list(lane_hashes(build_snapshot(map or self.map)))
		users = list(USERS.values())
		return [{"scope": s, "user": users[i % len(users)], "designation": "Head"} for i, s in enumerate(scopes)]

	def submit(self, map: str | None = None, sigs=None) -> str:
		frappe.set_user(CONSULTANT)
		try:
			return pk.submit_for_review(map or self.map, sigs or self.signatories(map), "<svg/>")
		finally:
			frappe.set_user("Administrator")

	def approve_all(self, pack: str) -> None:
		for row in frappe.get_doc(pk.PACK, pack).signatories:
			if row.status == "Pending":
				frappe.set_user(row.user)
				pk.act(pack, row.scope, "Approve")
		frappe.set_user("Administrator")


class TestPack(PackTestCase):
	def test_submit_creates_v1(self):
		name = self.submit()
		doc = frappe.get_doc(pk.PACK, name)
		self.assertEqual((doc.version, doc.status), ("1.0", "In Review"))
		self.assertEqual(json.loads(doc.lane_hashes), lane_hashes(build_snapshot(self.map)))
		self.assertEqual({r.scope for r in doc.signatories}, set(json.loads(doc.lane_hashes)))
		self.assertTrue(all(r.status == "Pending" for r in doc.signatories))
		self.assertEqual(doc.submitted_by, CONSULTANT)

	def test_empty_design_refused(self):
		for name in frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, pluck="name"):
			frappe.db.delete("Flowlane Map Step", {"name": name})
		with self.assertRaises(frappe.ValidationError):
			self.submit(sigs=[{"scope": "Overall", "user": USERS["a"]}])

	def test_single_in_review_per_scope(self):
		self.submit()
		with self.assertRaises(frappe.ValidationError):
			self.submit()

	def test_missing_signatory_and_permissions(self):
		with self.assertRaises(frappe.ValidationError):
			self.submit(sigs=self.signatories()[1:])
		frappe.set_user(USERS["a"])
		with self.assertRaises(frappe.PermissionError):
			pk.submit_for_review(self.map, self.signatories(), "")

	def test_signatory_scope_enforced(self):
		name = self.submit()
		row = frappe.get_doc(pk.PACK, name).signatories[0]
		other = next(u for u in USERS.values() if u != row.user)
		frappe.set_user(other)
		with self.assertRaises(frappe.PermissionError):
			pk.act(name, row.scope, "Approve")
		frappe.set_user(CONSULTANT)  # no Intel Approver
		with self.assertRaises(frappe.PermissionError):
			pk.act(name, row.scope, "Approve")

	def test_reject_keeps_in_review_and_withdraw(self):
		name = self.submit()
		row = frappe.get_doc(pk.PACK, name).signatories[0]
		frappe.set_user(row.user)
		self.assertEqual(pk.act(name, row.scope, "Reject", "no")["status"], "In Review")
		frappe.set_user(CONSULTANT)
		pk.withdraw(name)
		self.assertEqual(frappe.db.get_value(pk.PACK, name, "status"), "Withdrawn")

	def test_all_approved_signs_and_supersedes(self):
		first = self.submit()
		self.approve_all(first)
		doc = frappe.get_doc(pk.PACK, first)
		self.assertEqual(doc.status, "Signed")
		self.assertTrue(doc.effective_from)
		second = self.submit()
		self.assertEqual(frappe.db.get_value(pk.PACK, second, "version"), "1.1")
		self.approve_all(second)
		self.assertEqual(frappe.db.get_value(pk.PACK, first, "status"), "Superseded")
		self.assertEqual(frappe.db.get_value(pk.PACK, second, "status"), "Signed")
		self.assertEqual(frappe.db.count(pk.PACK, {"company": "_Test Intel Co", "status": "Signed"}), 1)

	def test_tamper_invalidates_approvals(self):
		name = self.submit()
		rows = frappe.get_doc(pk.PACK, name).signatories
		frappe.set_user(rows[0].user)
		pk.act(name, rows[0].scope, "Approve")
		snap = json.loads(frappe.db.get_value(pk.PACK, name, "snapshot"))
		snap["scope"].append({"kind": "In", "text": "tampered"})
		frappe.db.set_value(pk.PACK, name, "snapshot", json.dumps(snap))
		frappe.set_user(rows[1].user)
		with self.assertRaises(frappe.ValidationError):
			pk.act(name, rows[1].scope, "Approve")
		self.assertEqual(frappe.db.get_value(pk.PACK, name, "status"), "In Review")

	def test_frozen_pack_not_editable(self):
		name = self.submit()
		doc = frappe.get_doc(pk.PACK, name)
		doc.snapshot = "{}"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_reject_then_approve_rest_stays_in_review(self):
		name = self.submit()
		rows = frappe.get_doc(pk.PACK, name).signatories
		frappe.set_user(rows[0].user)
		pk.act(name, rows[0].scope, "Reject")
		self.approve_all(name)
		self.assertEqual(frappe.db.get_value(pk.PACK, name, "status"), "In Review")

	def test_two_signed_history_supersedes_all(self):
		first = self.submit()
		frappe.db.set_value(pk.PACK, first, "status", "Signed")  # legacy second Signed pack
		old = frappe.copy_doc(frappe.get_doc(pk.PACK, first))
		old.status = "Signed"
		frappe.flags.intel_pack_write = True
		old.insert(ignore_permissions=True)
		frappe.flags.intel_pack_write = None
		third = self.submit()
		self.approve_all(third)
		self.assertEqual(frappe.db.count(pk.PACK, {"company": "_Test Intel Co", "status": "Signed"}), 1)

	def test_signed_signatories_frozen(self):
		first = self.submit()
		self.approve_all(first)
		doc = frappe.get_doc(pk.PACK, first)
		doc.signatories[0].user = USERS["d"] if doc.signatories[0].user != USERS["d"] else USERS["a"]
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_schema_upgrade_explained_and_minor(self):
		first = self.submit()
		self.approve_all(first)
		old = build_snapshot(self.map, schema=1)  # as signed before step cards (Plan 9)
		frappe.db.set_value(
			pk.PACK, first, {"snapshot": json.dumps(old, sort_keys=True), "lane_hashes": json.dumps(lane_hashes(old), sort_keys=True)}
		)
		second = self.submit()
		doc = frappe.get_doc(pk.PACK, second)
		self.assertTrue(json.loads(doc.change_summary)["schema_upgrade"])
		self.assertEqual(doc.version, "1.1")  # the design did not change: no major bump for the card upgrade
		self.assertNotIn("schema_upgrade", json.loads(frappe.db.get_value(pk.PACK, first, "change_summary") or "{}"))

	def test_next_version_tolerates_malformed(self):
		self.assertEqual(pk._next_version(frappe._dict(version="abc"), {"L": "x"}, {}), "1.0")
