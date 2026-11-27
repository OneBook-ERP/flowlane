"""Allowlist rebuild of the client-drawn process map SVG before it is frozen into a pack.

The browser sends markup it serialised from the editor canvas. Nothing in it is trusted: the tree is
parsed without DTDs, entities or network, and a fresh tree is built from a small drawing vocabulary.
Anything outside that vocabulary (script, style, href, event handlers, foreign content) is dropped.
"""

import re

import frappe
from lxml import etree

SVG_NS = "http://www.w3.org/2000/svg"
MAX_BYTES = 2 * 1024 * 1024

ELEMENTS = frozenset(
	("svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "title", "defs", "marker")
)
ATTRIBUTES = frozenset(
	(
		"d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "viewBox", "transform",
		"fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "opacity",
		"fill-opacity", "stroke-opacity", "font-size", "font-weight", "font-family", "text-anchor",
		"dominant-baseline", "id", "class", "points", "marker-end", "marker-start", "refX", "refY", "markerWidth",
		"markerHeight", "orient", "markerUnits", "preserveAspectRatio",
	)
)  # fmt: skip
# Plain drawing values: numbers, colours, names, transforms. No quotes, colons, semicolons or escapes.
_VALUE = re.compile(r"^[\w\s#.,%()+\-/]*$")
_URL = re.compile(r"url\(", re.I)
_LOCAL_URL = re.compile(r"^url\(#[\w-]+\)$")
_DTD = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.I)


def sanitize_svg(raw: str | None) -> str:
	"""Return a rebuilt, inert SVG, or "" for empty input. Throws on anything that is not a plain SVG."""
	return SvgSanitizer(raw).run()


class SvgSanitizer:
	def __init__(self, raw: str | None):
		self.raw = (raw or "").strip()

	def run(self) -> str:
		if not self.raw:
			return ""
		root = self._parse()
		clean = etree.Element(f"{{{SVG_NS}}}svg", nsmap={None: SVG_NS})
		self._copy(root, clean)
		return etree.tostring(clean, encoding="unicode")

	def _parse(self):
		if len(self.raw.encode()) > MAX_BYTES:
			_reject(frappe._("The diagram is too large"))
		if _DTD.search(self.raw):
			_reject(frappe._("The diagram must not declare a DOCTYPE or entities"))
		parser = etree.XMLParser(
			resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False,
			huge_tree=False, remove_comments=True, remove_pis=True,
		)  # fmt: skip
		try:
			root = etree.fromstring(self.raw.encode(), parser)
		except etree.XMLSyntaxError:
			_reject(frappe._("The diagram is not valid SVG"))
		if root.getroottree().docinfo.doctype or _local_name(root) != "svg":
			_reject(frappe._("The diagram must be an SVG"))
		return root

	def _copy(self, src, dst) -> None:
		for name, value in src.attrib.items():
			if _allowed_attribute(name, value):
				dst.set(name, value)
		dst.text = src.text
		for child in src:
			if not isinstance(child.tag, str):  # entity references, stray nodes
				continue
			name = _local_name(child)
			if name in ELEMENTS:
				self._copy(child, etree.SubElement(dst, f"{{{SVG_NS}}}{name}"))
				dst[-1].tail = child.tail
			elif child.tail:
				_append_text(dst, child.tail)


def _allowed_attribute(name: str, value: str) -> bool:
	# Namespaced names (xlink:href, xml:base, ...) arrive as "{ns}local" and never match the allowlist.
	if name not in ATTRIBUTES or not _VALUE.match(value):
		return False
	return not _URL.search(value) or bool(_LOCAL_URL.match(value.strip()))


def _local_name(el) -> str | None:
	q = etree.QName(el)
	return q.localname if q.namespace in (None, SVG_NS) else None


def _append_text(parent, text: str) -> None:
	if len(parent):
		parent[-1].tail = (parent[-1].tail or "") + text
	else:
		parent.text = (parent.text or "") + text


def _reject(message: str) -> None:
	frappe.throw(message, title=frappe._("Diagram rejected"))
