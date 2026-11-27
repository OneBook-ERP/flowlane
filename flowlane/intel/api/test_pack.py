import frappe

from flowlane.intel.api import pack as pack_api
from flowlane.intel.signoff.snapshot import build_snapshot, lane_hashes
from flowlane.intel.signoff.test_pack import CONSULTANT, USERS, PackTestCase

SVG = '<svg xmlns="http://www.w3.org/2000/svg" onload="x()"><script>1</script><rect/></svg>'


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
		self.assertTrue(pack_api.download_pdf(pack).endswith(".pdf"))
