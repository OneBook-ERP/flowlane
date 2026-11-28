import csv
import io
import json

import frappe
from frappe.utils import now_datetime

from flowlane.intel.api import govern, govern_setup
from flowlane.intel.design.testing import TEST_COMPANY
from flowlane.intel.govern import audit, stats
from flowlane.intel.govern.test_cases import MR, PI, PO, USER, CaseTestCase, snapshot

LANE_MANAGER = "intel-lane-mgr-t@example.com"
ANALYST = "intel-analyst-t@example.com"
EXC = "Intel Exception"


def full_snapshot():
	"""The test helper's snapshot lacks the keys the pack graph builder reads."""
	snap = snapshot()
	snap["gaps"], snap["scope"] = [], []
	for c in snap["connections"]:
		c["label"] = None
	return snap


class TestGovernApi(CaseTestCase):
	def setUp(self):
		super().setUp()
		for email, role in ((LANE_MANAGER, "Lane Manager"), (ANALYST, "Process Analyst")):
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0, "roles": [{"role": role}]}).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.set_single_value, "Intel Settings", "visibility_mode", frappe.db.get_single_value("Intel Settings", "visibility_mode") or "Analyst-all")

	def mined(self, stages=("mr", "po", "pi")):
		chain = self.chain(stages=stages)
		self.pack = self.make_pack(full_snapshot())
		for doctype, key in ((MR, "mr"), (PO, "po"), (PI, "pi")):
			if key in chain:
				self.event(doctype, chain[key], "Created", USER, "Purchase")
		self.build()
		stats.compute_stats("P2P", TEST_COMPANY)
		return chain

	def test_governance_headline_shape(self):
		self.mined()
		data = govern.get_governance(self.pack)
		self.assertEqual(
			set(data["headline"]),
			{"cases", "measured", "unmeasured", "conforming_pct", "path_pct", "role_pct", "approval_pct", "approval_unchecked", "exceptions_open"},
		)
		self.assertGreaterEqual(data["headline"]["measured"], 1)
		self.assertLess(data["headline"]["conforming_pct"], 100)  # PO -> PI skips the receipt
		self.assertTrue({n["id"] for n in data["graph"]["nodes"]} >= {PO, PI})
		deviation = [d for d in data["deviation_edges"] if d["transition"] == f"{PO} -> {PI}"]
		self.assertEqual(len(deviation), 1)
		edge = next(e for e in data["graph"]["edges"] if e["usage"] == "deviation")
		self.assertEqual(edge["intel_state"], "Deviation")
		designed = next(e for e in data["graph"]["edges"] if (e["from"], e["to"]) == (MR, PO))
		self.assertEqual((designed["usage"], designed["count"]), ("used", 1))

	def test_direct_po_shows_as_deviation_edge_from_new(self):
		direct = self.chain(stages=("po",))
		self.pack = self.make_pack(full_snapshot())
		self.event(PO, direct["po"], "Created", USER, "Purchase")
		self.build()
		stats.compute_stats("P2P", TEST_COMPANY)
		data = govern.get_governance(self.pack)
		self.assertEqual([(d["from"], d["to"], d["count"]) for d in data["deviation_edges"]], [("__new__", PO, 1)])
		node = next(n for n in data["graph"]["nodes"] if n["id"] == "__new__")
		self.assertEqual((node["label"], node["doctype"]), ("New", "__new__"))
		edge = next(e for e in data["graph"]["edges"] if e["usage"] == "deviation")
		self.assertEqual((edge["from"], edge["to"], edge["count"]), ("__new__", PO, 1))
		docs = govern.get_documents(self.pack, "__new__", PO)
		self.assertEqual([r["to_name"] for r in docs["rows"]], [direct["po"]])
		self.assertEqual(docs["total"], 1)

	def test_multi_word_kind_in_path_label_yields_a_deviation(self):
		from flowlane.intel.govern import report

		self.mined()
		label = "Purchase Order -> Payment Entry (Payment Reference)"
		frappe.get_doc(
			{"doctype": "Intel Exception", "pack": self.pack, "company": TEST_COMPANY, "cycle": "P2P", "exception_type": "Path", "transition": label, "ref_doctype": PO, "ref_name": "X-1", "fingerprint": "t-multi-word"}
		).insert(ignore_permissions=True, ignore_links=True)
		self.assertIn({"from_doctype": PO, "to_doctype": "Payment Entry", "count": 1}, report.path_deviations(self.pack))

	def test_lane_manager_cannot_read_exceptions_through_the_resource_api(self):
		self.mined()
		frappe.set_user(LANE_MANAGER)
		for doctype in ("Intel Exception", "Intel Event", "Intel Case", "Intel User Lane"):
			with self.assertRaises(frappe.PermissionError, msg=doctype):
				frappe.get_list(doctype)
		self.assertTrue(frappe.get_list("Intel Signed Pack"))  # the pack itself stays readable

	def test_approver_emails_masked_in_approval_rows(self):
		self.mined()
		frappe.db.set_single_value("Intel Settings", "visibility_mode", "Lane-masked")
		exc = frappe.get_all(EXC, filters={"company": TEST_COMPANY}, pluck="name")[0]
		frappe.db.set_value(EXC, exc, {"exception_type": "Approval", "user": None, "actual": f"'Approved' set by {USER} (Purchase), x@y.com (no lane), not lane Stock"})
		frappe.set_user(LANE_MANAGER)
		row = next(r for r in govern.list_exceptions(self.pack)["rows"] if r["name"] == exc)
		self.assertNotIn(USER, row["actual"])
		self.assertNotIn("x@y.com", row["actual"])
		self.assertIn("Purchase", row["actual"])

	def test_stale_exceptions_hidden_by_default(self):
		self.mined()
		name = frappe.get_all(EXC, filters={"company": TEST_COMPANY}, pluck="name")[0]
		frappe.db.set_value(EXC, name, "stale", 1)
		self.assertNotIn(name, [r["name"] for r in govern.list_exceptions(self.pack)["rows"]])
		self.assertIn(name, [r["name"] for r in govern.list_exceptions(self.pack, include_stale=1)["rows"]])

	def test_masking_for_lane_manager(self):
		self.mined()
		frappe.db.set_single_value("Intel Settings", "visibility_mode", "Lane-masked")
		frappe.get_doc({"doctype": "Intel User Lane", "user": LANE_MANAGER, "lane": "Stock", "company": TEST_COMPANY}).insert(ignore_permissions=True)
		exc = frappe.get_all(EXC, filters={"company": TEST_COMPANY}, pluck="name")[0]
		frappe.db.set_value(EXC, exc, {"exception_type": "Role", "user": USER, "lane": "Purchase", "actual": f"{USER} (Purchase) did Create"})
		other = frappe.get_all(EXC, filters={"company": TEST_COMPANY, "name": ["!=", exc]}, pluck="name")[0]
		frappe.db.set_value(EXC, other, {"user": LANE_MANAGER, "lane": "Stock"})
		frappe.set_user(LANE_MANAGER)
		rows = {r["name"]: r for r in govern.list_exceptions(self.pack)["rows"]}
		self.assertIsNone(rows[exc]["user"])
		self.assertNotIn(USER, rows[exc]["actual"])
		self.assertIn("Purchase", rows[exc]["actual"])
		self.assertEqual(rows[other]["user"], LANE_MANAGER)  # own lane: names visible
		self.assertTrue(govern.get_governance(self.pack)["masked"])
		with self.assertRaises(frappe.PermissionError):
			govern.review_exception(exc, "Justified", "x")
		frappe.set_user(ANALYST)
		self.assertEqual({r["name"]: r for r in govern.list_exceptions(self.pack)["rows"]}[exc]["user"], USER)

	def test_review_accepted_adds_change_request(self):
		chain = self.mined()
		exc = next(r for r in govern.list_exceptions(self.pack)["rows"] if r["exception_type"] == "Path")
		frappe.set_user(ANALYST)
		with self.assertRaises(frappe.ValidationError):
			govern.review_exception(exc["name"], "Accepted into design", "")
		govern.review_exception(exc["name"], "Accepted into design", "Skip the receipt for services")
		govern.review_exception(exc["name"], "Accepted into design", "Skip the receipt for services")  # idempotent
		row = frappe.db.get_value(EXC, exc["name"], ["status", "reviewed_by", "justification"], as_dict=True)
		self.assertEqual((row.status, row.reviewed_by), ("Accepted into design", ANALYST))
		items = frappe.get_all("Intel Scope Item", filters={"process_map": self.map, "text": ["like", "Change request:%"]}, pluck="text")
		self.assertEqual(len(items), 1)
		self.assertIn("Skip the receipt", items[0])
		self.assertIn(chain["pi"], items[0])

	def test_documents_for_edge(self):
		chain = self.mined()
		data = govern.get_documents(self.pack, PO, PI)
		self.assertEqual([(r["from_name"], r["to_name"]) for r in data["rows"]], [(chain["po"], chain["pi"])])
		self.assertTrue(data["rows"][0]["to_url"].startswith("/app/purchase-invoice/"))

	def test_audit_csv_guards_formulas_and_pdf_renders(self):
		self.mined()
		exc = frappe.get_all(EXC, filters={"company": TEST_COMPANY}, pluck="name")[0]
		frappe.db.set_value(EXC, exc, {"status": "Justified", "justification": "=HYPERLINK(\"http://x\")", "actual": "<b>bold</b>"})
		content, name = audit.render_audit(self.pack, None, None, "csv")
		self.assertTrue(name.endswith(".csv"))
		cells = [c for row in csv.reader(io.StringIO(content.decode("utf-8-sig"))) for c in row]
		self.assertIn("'=HYPERLINK(\"http://x\")", cells)
		self.assertFalse([c for c in cells if c.startswith(("=", "+", "@"))])
		pdf, _ = audit.render_audit(self.pack, None, None, "pdf")
		self.assertTrue(pdf.startswith(b"%PDF"))
		self.assertEqual(audit.safe_cell("-1"), "'-1")
		self.assertEqual(audit.safe_cell("plain"), "plain")

	def test_audit_section_per_pack_version(self):
		self.mined()
		data = audit.audit_data(frappe.get_doc("Intel Signed Pack", self.pack), None, None)
		self.assertEqual([s["version"] for s in data["sections"]], ["1.0"])
		self.assertEqual(data["quality"]["events"], data["quality"]["exact"] + data["quality"]["approx"])

	def test_audit_forbidden_for_lane_manager(self):
		self.mined()
		frappe.set_user(LANE_MANAGER)
		with self.assertRaises(frappe.PermissionError):
			govern.download_audit(self.pack)


class TestGovernSetup(CaseTestCase):
	def test_suggest_and_save_lane(self):
		frappe.db.set_value("User", USER, "user_type", "System User")
		self.make_pack(full_snapshot())
		self.assertIn("Purchase", govern_setup.known_lanes())
		name = govern_setup.save_user_lane({"user": USER, "lane": "Purchase", "company": TEST_COMPANY})["name"]
		self.assertNotIn(USER, [r["user"] for r in govern_setup.suggest_user_lanes()])
		govern_setup.delete_user_lane(name)
		self.assertIn(USER, [r["user"] for r in govern_setup.suggest_user_lanes()])

	def test_capture_toggle_and_manual_event_validation(self):
		from flowlane.intel.govern import capture

		self.addCleanup(capture.clear_cache)
		self.addCleanup(frappe.db.set_single_value, "Intel Settings", "enable_event_capture", 0)
		govern_setup.set_capture(1)
		self.assertEqual(frappe.db.get_single_value("Intel Settings", "enable_event_capture"), 1)
		with self.assertRaises(frappe.ValidationError):
			govern_setup.add_manual_event("ToDo", "nope", "x")
		self.assertTrue(govern_setup.get_setup()["settings"]["enable_event_capture"])
