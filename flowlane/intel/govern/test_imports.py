import json

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.govern.imports import import_csv
from flowlane.intel.govern.manual import add_manual_event


class TestImports(IntegrationTestCase):
	def test_import_matches_and_reports_unmatched(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "import-target-xyz"}).insert()
		src = frappe.get_doc({"doctype": "Intel Import Source", "title": "t2-src", "target_doctype": "ToDo",
			"match_field": "description",
			"column_map": json.dumps({"ref": "doc", "ts": "when", "note": "memo", "user_or_lane": "who"})}).insert()
		csv_text = "doc,when,memo,who\nimport-target-xyz,2026-02-01 09:30:00,called,Buying\nno-such-doc,2026-02-01 09:30:00,x,Buying\n"
		f = frappe.get_doc({"doctype": "File", "file_name": "t2.csv", "content": csv_text, "is_private": 1}).insert()
		res = import_csv(src.name, f.file_url)
		self.assertEqual(res["imported"], 1)
		self.assertEqual(len(res["unmatched"]), 1)
		ev = frappe.get_all("Intel Event", filters={"ref_name": todo.name}, fields=["event", "source", "lane", "note"])
		self.assertEqual((ev[0].event, ev[0].source, ev[0].lane, ev[0].note), ("Imported", "Import", "Buying", "called"))
		again = import_csv(src.name, f.file_url)  # dedupe
		self.assertEqual(again["imported"], 0)

	def test_bad_rows_reported_and_import_continues(self):
		for d in ("amb-xyz", "amb-xyz", "ok-xyz"):
			frappe.get_doc({"doctype": "ToDo", "description": d}).insert()
		src = frappe.get_doc({"doctype": "Intel Import Source", "title": "t2-src2", "target_doctype": "ToDo",
			"match_field": "description",
			"column_map": json.dumps({"ref": "doc", "ts": "when", "note": "memo", "user_or_lane": "who"})}).insert()
		csv_text = ("doc,when,memo,who\n,2026-02-01 09:00:00,a,L\namb-xyz,2026-02-01 09:00:00,b,L\n"
			"ok-xyz,not-a-date,c,L\nok-xyz,,d,L\nok-xyz,2026-02-01 09:00:00,e,L\n")
		f = frappe.get_doc({"doctype": "File", "file_name": "t2b.csv", "content": csv_text, "is_private": 1}).insert()
		res = import_csv(src.name, f.file_url)
		self.assertEqual(res["imported"], 1)
		reasons = [r["reason"] for r in res["unmatched"]]
		self.assertEqual(reasons, ["blank reference", "ambiguous match", "bad timestamp", "blank timestamp"])
		self.assertEqual(frappe.db.get_value("Intel Import Source", src.name, "unmatched_count"), 4)

	def test_match_field_validated(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Intel Import Source", "title": "t2-bad", "target_doctype": "ToDo",
				"match_field": "nope_field", "column_map": "{}"}).insert()

	def test_manual_event(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "manual-t2"}).insert()
		name = add_manual_event("ToDo", todo.name, "phoned vendor", "2026-02-02 10:00:00", "Buying", "phone")
		self.assertEqual(frappe.db.get_value("Intel Event", name, "source"), "Manual")


class TestImportAsConsultant(IntegrationTestCase):
	def test_intel_consultant_can_import(self):
		email = "intel-consultant-import@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "consultant", "send_welcome_email": 0, "roles": [{"role": "Intel Consultant"}]}).insert(ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "import-consultant-xyz"}).insert()
		src = frappe.get_doc({"doctype": "Intel Import Source", "title": "t-consultant", "target_doctype": "ToDo", "match_field": "description", "column_map": json.dumps({"ref": "doc", "ts": "when", "note": "memo", "user_or_lane": "who"})}).insert()
		f = frappe.get_doc({"doctype": "File", "file_name": "tc.csv", "content": "doc,when,memo,who\nimport-consultant-xyz,2026-02-01 09:30:00,called,Buying\n", "is_private": 1}).insert()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(email)
		res = import_csv(src.name, f.file_url)
		self.assertEqual((res["imported"], res["unmatched"]), (1, []))
		self.assertTrue(frappe.get_all("Intel Event", filters={"ref_name": todo.name}, ignore_permissions=True))
