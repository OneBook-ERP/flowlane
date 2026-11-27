import base64
import re
from unittest.mock import patch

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
		self.assertIn("Signatories", html)

	def test_map_is_an_image_not_inline_markup(self):
		svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><image href="http://127.0.0.1:1/x"/><rect width="10" height="10"/></svg>'
		frappe.db.set_value("Intel Signed Pack", self.pack, "diagram_svg", svg)  # as if stored before the sanitiser
		html = render_pack_html(self.pack)
		self.assertNotIn("<svg", html)
		src = re.search(r'<img src="data:image/svg\+xml;base64,([^"]+)"', html)
		self.assertTrue(src)
		embedded = base64.b64decode(src.group(1)).decode()
		self.assertIn("<rect", embedded)
		self.assertNotIn("http://127", embedded)
		self.assertIn('width="680"', embedded)

	def test_no_local_file_access_option(self):
		with patch("flowlane.intel.signoff.pdf.get_pdf", return_value=b"%PDF") as get_pdf:
			render_pack_pdf(self.pack)
		self.assertNotIn("enable-local-file-access", get_pdf.call_args.args[1])
