import frappe

from flowlane.intel.api import pack as pack_api
from flowlane.intel.design.testing import TEST_COMPANY_2, ensure_test_company
from flowlane.intel.signoff.snapshot import build_snapshot, lane_hashes
from flowlane.intel.signoff.test_pack import CONSULTANT, USERS, PackTestCase

SVG = '<svg xmlns="http://www.w3.org/2000/svg" onload="x()"><script>1</script><image href="http://127.0.0.1:1/x"/><rect/></svg>'


class TestPackApi(PackTestCase):
	def _submit(self, users):
		scopes = list(lane_hashes(build_snapshot(self.map)))
		signers = [{"scope": s, "user": users[i % len(users)], "designation": "Owner"} for i, s in enumerate(scopes)]
		frappe.set_user(CONSULTANT)
		return pack_api.submit_for_review(self.map, signers, SVG), scopes

	def test_get_pack_my_scopes(self):
		pack, scopes = self._submit([USERS["a"], USERS["b"]])
		data = pack_api.get_pack(pack)
		self.assertEqual(data["my_scopes"], [])
		self.assertTrue(data["can_withdraw"])
		self.assertEqual({n["id"] for n in data["graph"]["nodes"]} >= {"Purchase Order"}, True)
		self.assertNotIn("<script", frappe.db.get_value("Intel Signed Pack", pack, "diagram_svg"))
		self.assertNotIn("onload", frappe.db.get_value("Intel Signed Pack", pack, "diagram_svg"))
		self.assertNotIn("href", frappe.db.get_value("Intel Signed Pack", pack, "diagram_svg"))
		frappe.set_user(USERS["a"])
		mine = pack_api.get_pack(pack)["my_scopes"]
		self.assertEqual(mine, [s for i, s in enumerate(scopes) if i % 2 == 0])

	def test_act_via_api(self):
		pack, scopes = self._submit([USERS["a"]])
		frappe.set_user(USERS["a"])
		for scope in scopes:
			result = pack_api.act(pack, scope, "Approve")
		self.assertEqual(result["status"], "Signed")
		data = pack_api.get_pack(pack)
		self.assertEqual(data["pack"]["status"], "Signed")
		self.assertEqual(data["my_scopes"], [])
		self.assertTrue(self._download(pack).startswith(b"%PDF"))

	def _download(self, pack) -> bytes:
		frappe.local.response = frappe._dict()
		pack_api.download_pdf(pack)
		response = frappe.local.response
		self.assertEqual(response.type, "download")
		self.assertTrue(response.filename.endswith(".pdf"))
		return response.filecontent

	def _files(self, pack) -> int:
		return frappe.db.count("File", {"attached_to_doctype": "Intel Signed Pack", "attached_to_name": pack})

	def test_pdf_streamed_in_review_stored_once_when_signed(self):
		pack, scopes = self._submit([USERS["a"]])
		frappe.set_user(USERS["a"])
		self._download(pack)
		self.assertEqual(self._files(pack), 0)
		self.assertIsNone(frappe.db.get_value("Intel Signed Pack", pack, "pdf"))
		for scope in scopes:
			pack_api.act(pack, scope, "Approve")
		first = self._download(pack)
		second = self._download(pack)
		self.assertEqual(first, second)
		self.assertEqual(self._files(pack), 1)
		self.assertTrue(frappe.db.get_value("Intel Signed Pack", pack, "pdf"))

	def test_state_changing_endpoints_are_post_only(self):
		for name in ("act", "withdraw", "submit_for_review", "download_pdf"):
			fn = getattr(pack_api, name)
			self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func.get(fn), ["POST"], name)
		self.assertIn(pack_api.get_pack, frappe.whitelisted)

	def test_diagram_frozen_and_sanitised_on_desk_writes(self):
		pack, _ = self._submit([USERS["a"]])
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Intel Signed Pack", pack)
		doc.diagram_svg = '<svg xmlns="http://www.w3.org/2000/svg"><circle r="3"/></svg>'
		self.assertRaises(frappe.ValidationError, doc.save)
		frappe.db.rollback()
		new = frappe.new_doc("Intel Signed Pack")
		new.diagram_svg = '<svg xmlns="http://www.w3.org/2000/svg"><image href="http://x/y"/><rect/></svg>'
		new.run_method("validate")
		self.assertNotIn("image", new.diagram_svg)
		self.assertIn("<rect", new.diagram_svg)

	def test_company_user_permission_limits_reads(self):
		pack, _ = self._submit([USERS["a"]])
		ensure_test_company(TEST_COMPANY_2, "TIC2")
		perm = frappe.get_doc({"doctype": "User Permission", "user": USERS["b"], "allow": "Company", "for_value": TEST_COMPANY_2}).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "User Permission", perm.name, force=True, ignore_permissions=True)
		frappe.set_user(USERS["b"])
		self.assertRaises(frappe.PermissionError, pack_api.get_pack, pack)
		self.assertNotIn(pack, [p.name for p in pack_api.list_packs()])
		frappe.set_user(USERS["a"])
		self.assertEqual(pack_api.get_pack(pack)["pack"]["name"], pack)
