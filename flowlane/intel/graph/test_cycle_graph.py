import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.graph.cycle_graph import build_cycle_graph


class TestCycleGraph(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()

	def _edge(self, graph, from_dt, to_dt, kind=None):
		return next(
			e
			for e in graph["edges"]
			if e["from"] == from_dt and e["to"] == to_dt and (kind is None or e["kind"] == kind)
		)

	def test_cycle_graph_p2p_contents(self):
		graph = build_cycle_graph("P2P")
		ids = {n["id"] for n in graph["nodes"]}
		self.assertTrue({"Purchase Order", "Purchase Receipt", "Purchase Invoice", "__new__"} <= ids)
		self.assertIn("Skip receipt", self._edge(graph, "Purchase Order", "Purchase Invoice")["variants"])
		po_pr = [e for e in graph["edges"] if (e["from"], e["to"]) == ("Purchase Order", "Purchase Receipt")]
		self.assertTrue(any(e["partial_allowed"] for e in po_pr))
		self.assertTrue(all(e["loop"] is None for e in po_pr))
		amend = self._edge(graph, "Purchase Invoice", "Purchase Invoice", "Amend")
		self.assertEqual(amend["loop"], "rework")
		self.assertEqual(len(graph["variants"]), 13)
		standard = next(v for v in graph["variants"] if v["name"] == "Standard")
		pinned = [e for e in po_pr if e["id"] in standard["edge_ids"]]
		self.assertEqual(len(pinned), 1)
		self.assertTrue(pinned[0]["method"].endswith("purchase_order.make_purchase_receipt"))
		po_node = next(n for n in graph["nodes"] if n["id"] == "Purchase Order")
		self.assertIn("Purchase Manager", po_node["roles"])
		self.assertEqual(next(n for n in graph["nodes"] if n["id"] == "__new__")["roles"], [])
		self.assertTrue(all(not e["blocked"] for e in po_pr))
		self.assertEqual(graph["lanes"], list(dict.fromkeys(n["lane"] for n in graph["nodes"])))

	def test_gate_reflects_settings(self):
		original = frappe.db.get_single_value("Buying Settings", "pr_required")
		try:
			for value, blocked in (("Yes", True), ("No", False)):
				frappe.db.set_single_value("Buying Settings", "pr_required", value)
				edge = self._edge(build_cycle_graph("P2P"), "Purchase Order", "Purchase Invoice", "Mapper")
				self.assertEqual(edge["blocked"], blocked, value)
		finally:
			frappe.db.set_single_value("Buying Settings", "pr_required", original)

	def test_missing_member_doctype_is_skipped(self):
		frappe.get_doc(
			{
				"doctype": "Intel Cycle",
				"cycle_name": "ZTEST",
				"title": "Z",
				"members": [
					{"member_doctype": "Purchase Order"},
					{"member_doctype": "Nonexistent DocType"},
				],
			}
		).insert(ignore_permissions=True, ignore_links=True)
		graph = build_cycle_graph("ZTEST")
		self.assertTrue(any("Nonexistent DocType" in note for note in graph["notes"]))
		self.assertNotIn("Nonexistent DocType", {n["id"] for n in graph["nodes"]})

	def test_edge_flags_and_related(self):
		graph = build_cycle_graph("P2P")
		self.assertTrue(self._edge(graph, "Purchase Order", "Purchase Invoice", "Mapper")["in_variant"])
		self.assertFalse(self._edge(graph, "Purchase Invoice", "Purchase Receipt", "Mapper")["in_variant"])
		self.assertTrue(self._edge(graph, "Purchase Invoice", "Purchase Invoice", "Amend")["in_variant"])
		self.assertNotIn("Dashboard", {e["kind"] for e in graph["edges"]})
		self.assertTrue(graph["related"])
		self.assertTrue(all(r["kind"] == "Dashboard" for r in graph["related"]))
		self.assertTrue(all(e["source"] for e in graph["edges"]))
