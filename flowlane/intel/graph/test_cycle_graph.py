import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog.seed import ensure_catalog
from flowlane.intel.graph.cycle_graph import build_cycle_graph
from flowlane.intel.test_nodes import make_subtyped_cycle

MT = "Material Transfer"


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

	def test_p2p_graph_unchanged(self):
		"""No discriminator: node id == doctype, edge id == transition name, no sub-type keys anywhere."""
		for cycle in ("P2P", "O2C"):
			graph = build_cycle_graph(cycle)
			members = frappe.get_all("Intel Cycle Member", filters={"parent": cycle}, pluck="member_doctype", order_by="idx asc")
			self.assertEqual([n["id"] for n in graph["nodes"]], [*members, "__new__"])
			self.assertTrue(all(n["label"] == n["id"] or n["id"] == "__new__" for n in graph["nodes"]))
			self.assertTrue(all("subtype" not in n for n in graph["nodes"]))
			for edge in graph["edges"]:
				self.assertNotIn("transition", edge)
				row = frappe.db.get_value("Intel Transition", edge["id"], ["from_doctype", "to_doctype", "kind"])
				self.assertEqual(tuple(row), (edge["from"], edge["to"], edge["kind"]))

	def test_subtype_graph_pairs_edges_by_variant(self):
		cycle = make_subtyped_cycle()
		graph = build_cycle_graph(cycle)
		se_mt, se_mi = "Stock Entry·" + MT, "Stock Entry·Material Issue"
		mr_mt, mr_mi = "Material Request·" + MT, "Material Request·Material Issue"
		by_id = {n["id"]: n for n in graph["nodes"]}
		self.assertEqual(by_id[se_mt]["label"], "Stock Entry · Material Transfer")
		self.assertEqual(by_id[se_mt]["subtype"], MT)
		self.assertEqual(by_id[se_mi]["lane"], "Manufacturing")
		self.assertNotIn("Stock Entry", by_id)
		mr_se = [e for e in graph["edges"] if e["kind"] == "Mapper" and e["from"].startswith("Material Request") and e["to"].startswith("Stock Entry")]
		# variant names one pairing -> only that pair, never the cross product
		self.assertEqual({(e["from"], e["to"]) for e in mr_se}, {(mr_mt, se_mt)})
		pinned = [e for e in mr_se if e["in_variant"]]
		self.assertEqual(len(pinned), 1)
		self.assertEqual(pinned[0]["variants"], ["Requested transfer"])
		self.assertTrue(all(e["id"] != e["transition"] for e in mr_se))
		self.assertEqual(graph["variants"][0]["edge_ids"], [pinned[0]["id"]])
		self.assertTrue(graph["variants"][0]["available"])
		# no variant names SE -> SE (make_stock_in_entry): one exploration edge (fan-out capped), first listed
		# from-node to the first different to-node, outside any variant
		se_se = [e for e in graph["edges"] if (e["method"] or "").endswith("make_stock_in_entry")]
		self.assertEqual([(e["from"], e["to"]) for e in se_se], [(se_mt, se_mi)])
		self.assertTrue(all(not e["in_variant"] for e in se_se))
		self.assertEqual(len({e["id"] for e in graph["edges"]}), len(graph["edges"]))
		self.assertNotIn(mr_mi, {e["from"] for e in mr_se})

	def test_named_unlisted_subtype_yields_no_edge(self):
		cycle = make_subtyped_cycle()
		variant = frappe.get_doc("Intel Variant", {"cycle": cycle, "variant_name": "Requested transfer"})
		variant.steps[0].to_subtype = "Repack"  # not listed for the cycle
		variant.save(ignore_permissions=True)
		graph = build_cycle_graph(cycle)
		mr_se = [e for e in graph["edges"] if e["from"].startswith("Material Request") and e["to"].startswith("Stock Entry")]
		self.assertEqual(mr_se, [])
		self.assertFalse(graph["variants"][0]["available"])
		self.assertEqual(graph["variants"][0]["edge_ids"], [])

	def test_code_edges_never_in_a_variant(self):
		frappe.get_doc(
			{
				"doctype": "Intel Transition",
				"fingerprint": frappe.generate_hash(length=40),
				"from_doctype": "Purchase Order",
				"to_doctype": "Purchase Receipt",
				"kind": "Code",
				"method": "code:fixture.make_pr:1",
				"app": "demo_app",
				"is_custom_app": 1,
				"inferred_via": "Hook:on_submit",
				"active": 1,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)
		from flowlane.intel.api.explorer import get_cycle_graph

		graph = get_cycle_graph("P2P")
		(code,) = [e for e in graph["edges"] if e["method"] == "code:fixture.make_pr:1"]
		self.assertEqual((code["in_variant"], code["variants"], code["is_custom_app"], code["app"]), (False, [], True, "demo_app"))
		self.assertEqual(code["inferred_via"], "Hook:on_submit")
		self.assertIsInstance(code["observed"], int)
		self.assertTrue(all(not e["in_variant"] for e in graph["edges"] if e["kind"] == "Code"))

	def test_custom_code_edge_leaving_the_cycle_listed(self):
		row = {
			"doctype": "Intel Transition",
			"from_doctype": "Purchase Order",
			"to_doctype": "Project",
			"kind": "Code",
			"app": "demo_app",
			"inferred_via": "Hook:on_submit",
			"active": 1,
		}
		frappe.get_doc({**row, "fingerprint": frappe.generate_hash(length=40), "method": "code:f.a:1", "is_custom_app": 1}).insert(ignore_permissions=True)
		frappe.get_doc({**row, "fingerprint": frappe.generate_hash(length=40), "method": "code:f.b:1", "is_custom_app": 0}).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)
		outside = [e for e in build_cycle_graph("P2P")["code_outside"] if e["to"] == "Project"]
		self.assertEqual([(e["from"], e["app"], e["inferred_via"]) for e in outside], [("Purchase Order", "demo_app", "Hook:on_submit")])
