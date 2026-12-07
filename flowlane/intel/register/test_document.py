import frappe

from flowlane.intel.api import register as api
from flowlane.intel.register import document, sections
from flowlane.intel.signoff.pdf import render_document_html, render_document_pdf
from flowlane.intel.signoff.test_stages import StageTestCase


class TestDocument(StageTestCase):
	def test_sections_numbered_0_to_15(self):
		self.assertEqual([s.no for s in sections.SECTIONS], list(range(16)))
		self.assertEqual(
			[s.key for s in sections.SECTIONS],
			["control", "context", "scope", "flow", "step_cards", "settings", "roles", "register", "solution", "outputs", "integrations", "migration", "tests", "uat", "raid", "trace"],
		)
		self.assertEqual(sections.VIEW_SECTIONS["client"], (0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13))
		self.assertEqual(sections.VIEW_SECTIONS["builder"], tuple(range(16)))
		self.assertTrue({"control", "context", "scope", "flow", "step_cards", "settings", "roles", "register", "solution", "raid"} <= set(sections.BUILDERS))

	def test_client_view_sections_and_placeholders(self):
		req, el = self.register()
		api.save_gap_element({"name": el["name"], "design_notes": "SECRET-DESIGN-NOTE"})
		model = document.document_model(self.map, "client")
		self.assertTrue(model["meta"]["draft"])
		by_no = {s["no"]: s for s in model["sections"]}
		self.assertEqual(sorted(by_no), [0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13])
		for no in (9, 10, 11):  # Plan 13: the inventories are built (empty until the design records outputs, etc.)
			self.assertTrue(by_no[no]["built"])
		# Plan 12: §12 shows the Ready tests a B would sign, §13 the latest UAT run (none yet)
		self.assertEqual([t["test_id"] for t in by_no[12]["content"]["tests"]], ["TIC-P2P-T001a"])
		self.assertEqual(by_no[12]["content"]["tests"][0]["gap_id"], el["gap_id"])
		self.assertIsNone(by_no[13]["content"]["run"])
		self.assertNotIn("SECRET-DESIGN-NOTE", frappe.as_json(model))
		row = by_no[7]["content"]["rows"][0]
		self.assertEqual(row["req_id"], req["req_id"])
		self.assertEqual(row["elements"][0]["line"], "G1 · Budget code on the PO — C3 · T1 · XS")
		self.assertEqual(row["elements"][0]["solution_note"], "Custom field")
		self.assertIn("settings", by_no[5]["content"])  # Plan 13: the settings inventory replaced the placeholder note
		self.assertTrue(all(s["content"] for s in model["sections"]))

	def test_builder_view_has_all_sections_and_touch_points(self):
		req, el = self.register()
		api.save_gap_element({"name": el["name"], "design_notes": "validate hook", "needs": ["new_field"]})
		frappe.get_doc({"doctype": "Intel Decision", "process_map": self.map, "kind": "Decision", "text": "Use naming series", "decided_on": "2026-12-01"}).insert()
		model = document.document_model(self.map, "builder")
		by_key = {s["key"]: s for s in model["sections"]}
		self.assertEqual([s["no"] for s in model["sections"]], list(range(16)))
		sol = by_key["solution"]["content"]["elements"][0]
		self.assertEqual((sol["gap_id"], sol["design_notes"], sol["needs"]), (el["gap_id"], "validate hook", ["new_field"]))
		self.assertEqual(sol["approval"]["status"], "Approved")
		tp = sol["touch_points"]
		self.assertEqual(tp["doctype"], "Purchase Order")
		self.assertIn("Purchase Order Item", tp["child_tables"])
		self.assertIsInstance(tp["customisations"], list)
		self.assertEqual(by_key["raid"]["content"]["items"][0]["text"], "Use naming series")
		trace = by_key["trace"]["content"]  # Plan 12: traceability and build completeness, builder view only
		self.assertTrue(any(r["gap_id"] == el["gap_id"] and r["test_ids"] == ["TIC-P2P-T001a"] for r in trace["rows"]))
		self.assertIn("GAP_WITHOUT_ARTEFACT", trace["counts"])

	def test_pinned_view_reads_snapshots_only(self):
		req, el = self.register()
		a = self.signed("A")
		b = self.signed("B")
		pinned = document.document_model(self.map, "client", pack=a)
		self.assertFalse(pinned["meta"]["draft"])
		self.assertEqual((pinned["meta"]["pack_a"]["name"], pinned["meta"]["pack_b"]["name"]), (a, b))
		api.save_requirement({"name": req["name"], "story": "As a buyer I want something else so that z"})
		api.save_requirement({"process_map": self.map, "story": "As a CFO I want a new thing so that w", "disposition": "Fit"})
		frappe.get_doc({"doctype": "Intel Scope Item", "process_map": self.map, "kind": "Out of scope", "text": "Imports"}).insert()
		again = document.document_model(self.map, "client", pack=a)
		self.assertEqual(again["sections"], pinned["sections"])
		self.assertEqual(document.document_model(self.map, "client", pack=b)["sections"], pinned["sections"])
		live = document.document_model(self.map, "client")
		self.assertNotEqual({s["key"]: s for s in live["sections"]}["register"], {s["key"]: s for s in pinned["sections"]}["register"])

	def test_builder_view_refuses_pack(self):
		a = self.signed("A")
		self.assertRaisesRegex(frappe.ValidationError, "always live", document.document_model, self.map, "builder", a)
		self.assertRaisesRegex(frappe.ValidationError, "always live", document.document_model, self.map, "audit", a)
		self.assertEqual([s["no"] for s in document.document_model(self.map, "audit")["sections"]], [15])
		self.assertRaises(frappe.ValidationError, document.document_model, self.map, "nonsense")
		frappe.set_user("intel-reg-analyst-t@example.com")
		self.assertRaises(frappe.PermissionError, api.get_document, self.map, "builder")
		self.assertEqual(api.get_document(self.map, "client", a)["meta"]["pack_a"]["name"], a)

	def test_client_pdf_renders(self):
		req, _ = self.register()
		pdf = render_document_pdf(self.map)
		self.assertTrue(pdf.startswith(b"%PDF"))
		html = render_document_html(self.map)
		self.assertIn(req["req_id"], html)
		self.assertIn("Draft — not signed", html)
		self.assertIn("11. Data migration", html)  # Plan 13: §9–11 are built; nothing left "not in scope" for P2P
