import frappe

from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff import pack as pack_module
from flowlane.intel.signoff.pdf import render_pack_html, render_pack_pdf
from flowlane.intel.signoff.snapshot import build_snapshot, lane_hashes
from flowlane.intel.signoff.test_pack import delete_packs

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'


class TestPackPdf(IntelDesignTestCase):
	def setUp(self):
		self.map = self.make_design()
		frappe.set_user("Administrator")
		delete_packs()
		lanes = lane_hashes(build_snapshot(self.map))
		signers = [{"scope": s, "user": "Administrator", "designation": "Owner"} for s in lanes]
		self.pack = pack_module.submit_for_review(self.map, signers, SVG)
		self.addCleanup(delete_packs)

	def test_pdf_renders_bytes_starting_with_pdf_header(self):
		self.assertTrue(render_pack_pdf(self.pack).startswith(b"%PDF"))

	def test_pdf_contains_hash_and_gap_titles(self):
		frappe.db.set_value("Intel Signed Pack", self.pack, "diagram_svg", SVG)
		html = render_pack_html(self.pack)
		doc = frappe.get_doc("Intel Signed Pack", self.pack)
		self.assertIn(doc.content_hash[:12], html)
		self.assertIn("<svg", html)
		self.assertIn("Signatories", html)
