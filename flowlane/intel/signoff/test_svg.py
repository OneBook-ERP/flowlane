import re

import frappe
from frappe.tests import UnitTestCase

from flowlane.intel.signoff.svg import MAX_BYTES, sanitize_svg

P = "http://127.0.0.1:18777"
SVG_XMLNS = 'xmlns="http://www.w3.org/2000/svg"'
HEAD = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 100">'
# A slice of the editor's real output: markers, lanes, an arrow using url(#id), text and titles.
DEMO = (
	'<svg width="1184" height="340" viewBox="0 0 1488 428" xmlns="http://www.w3.org/2000/svg" font-family="Helvetica, Arial, sans-serif">'
	'<defs><marker id="arrow-94a3b8" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
	'<path d="M0,1 L10,5 L0,9 z" fill="#94a3b8"/></marker></defs>'
	'<g><rect x="0" y="0" width="1488" height="140" fill="#f8fafc"/><line x1="0" y1="0" x2="1488" y2="0" stroke="#e5e7eb"/>'
	'<text x="14" y="70" dominant-baseline="middle" font-size="12" font-weight="600" fill="#6b7280">Stock &amp; Purchase</text></g>'
	'<!----><g transform="translate(40,20)" class="node" opacity="0.9"><title>Purchase Order</title>'
	'<rect rx="8" width="150" height="56" fill="#fff" stroke="#c2410c" stroke-width="1.5"/><circle r="4" fill="#c2410c"/></g>'
	'<path d="M10,10 C20,20 30,30 40,40" fill="none" stroke="#94a3b8" marker-end="url(#arrow-94a3b8)"/></svg>'
)
# Anything that can make the PDF renderer or a browser reach out, run code or pull in a document.
NETWORK = re.compile(
	r"<\s*(script|iframe|frame|object|embed|foreignObject|image|img|link|style|meta|use|a)\b|href|on\w+\s*=|url\((?!#)|@import|javascript|file:|http:|DOCTYPE|ENTITY",
	re.I,
)

PROBES = {
	"nested script": HEAD + "<scr<script></script>ipt>document.write(1)</scr<script></script>ipt></svg>",
	"nested iframe": HEAD + f'</svg><ifr<iframe>ame src="{P}/x"></ifr<iframe>ame>',
	"script": HEAD + "<script>alert(1)</script><rect/></svg>",
	"cdata script": HEAD + "<script><![CDATA[alert(1)]]></script></svg>",
	"iframe": HEAD + f'<iframe src="{P}/secret"/></svg>',
	"foreignObject": HEAD + f'<foreignObject><iframe xmlns="http://www.w3.org/1999/xhtml" src="{P}/f"/></foreignObject></svg>',
	"image xlink http": HEAD + f'<image xlink:href="{P}/a" width="5" height="5"/></svg>',
	"image href file": HEAD + '<image href="file:///etc/passwd" width="5" height="5"/></svg>',
	"style import": HEAD + f"<style>@import url({P}/css);</style></svg>",
	"style attr url": HEAD + f'<rect style="fill:url({P}/c#a)" width="5" height="5"/></svg>',
	"fill url http": HEAD + f'<rect fill="url({P}/c#a)" width="5" height="5"/></svg>',
	"fill url mixed": HEAD + f'<rect fill="url(#a) url({P}/c)" width="5" height="5"/></svg>',
	"unquoted on": '<svg xmlns="http://www.w3.org/2000/svg" onload=alert(1)><rect onclick=alert(1)/></svg>',
	"quoted on": '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><rect onmouseover="x()"/></svg>',
	"breakout": HEAD + f'<rect/></svg><img src="{P}/img"><link rel="stylesheet" href="{P}/l">',
	"anchor": HEAD + '<a href="javascript:alert(1)"><text>x</text></a></svg>',
	"use": HEAD + f'<use href="{P}/s.svg#x"/></svg>',
	"doctype entity": f'<!DOCTYPE svg [<!ENTITY x SYSTEM "{P}/e">]><svg xmlns="http://www.w3.org/2000/svg"><text>&x;</text></svg>',
	"doctype only": '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd"><svg/>',
	"xml base": HEAD + f'<g xml:base="{P}/"><rect/></g></svg>',
	"meta refresh": HEAD + f'<meta xmlns="http://www.w3.org/1999/xhtml" http-equiv="refresh" content="0;url={P}"/></svg>',
	"entity javascript": HEAD + '<rect fill="javascript&#58;alert(1)"/></svg>',
	"pi stylesheet": f'<?xml-stylesheet href="{P}/x.css"?><svg xmlns="http://www.w3.org/2000/svg"/>',
	"html root": f'<html><body><iframe src="{P}"/></body></html>',
}


class TestSanitizeSvg(UnitTestCase):
	def test_probes_leave_nothing_network_capable(self):
		for label, payload in PROBES.items():
			with self.subTest(label):
				try:
					out = sanitize_svg(payload)
				except frappe.ValidationError:
					continue
				self.assertIsNone(NETWORK.search(out.replace(SVG_XMLNS, "")), f"{label}: {out}")

	def test_reassembly_and_breakout_are_rejected(self):
		for label in ("nested script", "nested iframe", "breakout", "doctype entity", "doctype only", "html root"):
			with self.subTest(label), self.assertRaises(frappe.ValidationError):
				sanitize_svg(PROBES[label])

	def test_demo_diagram_keeps_its_shapes(self):
		out = sanitize_svg(DEMO)
		tags = lambda s: sorted(re.findall(r"<(\w+)", s))  # noqa: E731
		self.assertEqual(tags(out), tags(DEMO))
		for kept in ('marker-end="url(#arrow-94a3b8)"', 'refX="9"', 'viewBox="0 0 1488 428"', "Stock &amp; Purchase", "<title>Purchase Order</title>"):
			self.assertIn(kept, out)
		self.assertEqual(sanitize_svg(out), out)

	def test_unsafe_parts_dropped_safe_parts_kept(self):
		out = sanitize_svg(HEAD + '<script>x</script><rect width="5" onclick="x()" style="fill:red"/>tail</svg>')
		self.assertEqual(out, '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="5"/>tail</svg>')

	def test_empty_and_oversize(self):
		self.assertEqual(sanitize_svg(""), "")
		self.assertEqual(sanitize_svg(None), "")
		big = '<svg xmlns="http://www.w3.org/2000/svg">' + "<rect/>" * (MAX_BYTES // 7 + 1) + "</svg>"
		with self.assertRaises(frappe.ValidationError):
			sanitize_svg(big)
