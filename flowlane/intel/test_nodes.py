import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel import nodes
from flowlane.intel.catalog.seed import ensure_catalog

CYCLE = "ZSUB"


def make_subtyped_cycle() -> str:
	"""Test cycle: Material Request and Stock Entry sub-typed, Stock Entry split across two lanes (never committed)."""
	for name in frappe.get_all("Intel Variant", filters={"cycle": CYCLE}, pluck="name"):
		frappe.delete_doc("Intel Variant", name, force=True)
	if frappe.db.exists("Intel Cycle", CYCLE):
		frappe.delete_doc("Intel Cycle", CYCLE, force=True)
	frappe.get_doc(
		{
			"doctype": "Intel Cycle",
			"cycle_name": CYCLE,
			"title": "Sub-type test",
			"anchor_doctype": "Stock Entry",
			"members": [
				{
					"member_doctype": "Material Request",
					"default_lane_hint": "Stock",
					"is_start": 1,
					"discriminator_field": "material_request_type",
					"discriminator_values": "Material Transfer\nMaterial Issue",
				},
				{
					"member_doctype": "Stock Entry",
					"default_lane_hint": "Stock",
					"discriminator_field": "purpose",
					"discriminator_values": "Material Transfer",
				},
				{
					"member_doctype": "Stock Entry",
					"default_lane_hint": "Manufacturing",
					"is_end": 1,
					"discriminator_field": "purpose",
					"discriminator_values": "Material Issue",
				},
			],
		}
	).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Intel Variant",
			"cycle": CYCLE,
			"variant_name": "Requested transfer",
			"is_default": 1,
			"steps": [
				{
					"sequence": 1,
					"from_doctype": "Material Request",
					"from_subtype": "Material Transfer",
					"to_doctype": "Stock Entry",
					"to_subtype": "Material Transfer",
					"kind": "Mapper",
					"method": "material_request.make_stock_entry",
				}
			],
		}
	).insert(ignore_permissions=True)
	return CYCLE


class TestNodes(IntegrationTestCase):
	def setUp(self):
		ensure_catalog()
		make_subtyped_cycle()

	def test_node_id_roundtrip(self):
		self.assertEqual(nodes.node_id("Purchase Order", None), "Purchase Order")
		self.assertEqual(nodes.split("Purchase Order"), ("Purchase Order", None))
		node = nodes.node_id("Stock Entry", "Manufacture")
		self.assertEqual(node, "Stock Entry·Manufacture")
		self.assertEqual(nodes.split(node), ("Stock Entry", "Manufacture"))
		self.assertEqual(nodes.label(node), "Stock Entry · Manufacture")
		self.assertEqual(nodes.label("Purchase Order"), "Purchase Order")

	def test_member_nodes_expand_subtypes(self):
		got = [(m["doctype"], m["subtype"], m["lane_hint"]) for m in nodes.member_nodes(CYCLE)]
		self.assertEqual(
			got,
			[
				("Material Request", "Material Transfer", "Stock"),
				("Material Request", "Material Issue", "Stock"),
				("Stock Entry", "Material Transfer", "Stock"),
				("Stock Entry", "Material Issue", "Manufacturing"),
			],
		)
		self.assertTrue(nodes.member_nodes(CYCLE)[0]["is_start"])
		self.assertTrue(nodes.member_nodes(CYCLE)[3]["is_end"])
		p2p = nodes.member_nodes("P2P")
		self.assertTrue(p2p and all(m["subtype"] is None for m in p2p))

	def test_unlisted_subtype_not_member(self):
		self.assertEqual(nodes.doc_node(CYCLE, "Stock Entry", {"purpose": "Material Issue"}), "Stock Entry·Material Issue")
		self.assertIsNone(nodes.doc_node(CYCLE, "Stock Entry", {"purpose": "Repack"}))
		self.assertIsNone(nodes.doc_node(CYCLE, "Stock Entry", {}))
		self.assertIsNone(nodes.doc_node(CYCLE, "Purchase Order", {}))
		self.assertEqual(nodes.doc_node("P2P", "Purchase Order", {"anything": 1}), "Purchase Order")
		self.assertIsNone(nodes.doc_node("P2P", "Stock Entry", {"purpose": "Manufacture"}))

	def test_member_filters_unify_discriminators(self):
		self.assertEqual(nodes.member_filters("P2P", "Payment Entry"), {"party_type": "Supplier"})
		self.assertEqual(nodes.member_filters("P2P", "Purchase Order"), {})
		self.assertEqual(
			nodes.member_filters(CYCLE, "Stock Entry"),
			{"purpose": ["in", ["Material Transfer", "Material Issue"]]},
		)

	def test_catch_all_plain_row(self):
		cycle = frappe.get_doc("Intel Cycle", CYCLE)
		cycle.append("members", {"member_doctype": "Stock Entry", "default_lane_hint": "Stock"})
		cycle.save(ignore_permissions=True)
		index = nodes.NodeIndex(CYCLE)
		self.assertEqual(index.doc_node("Stock Entry", {"purpose": "Material Issue"}), "Stock Entry·Material Issue")
		self.assertEqual(index.doc_node("Stock Entry", {"purpose": "Repack"}), "Stock Entry")
		self.assertEqual(index.discriminator("Stock Entry"), (None, None))
		self.assertEqual(index.member_filters("Stock Entry"), {})
		self.assertIn("Stock Entry", index.node_ids())

	def test_cycle_validates_discriminators(self):
		cycle = frappe.get_doc("Intel Cycle", CYCLE)
		cycle.append("members", {"member_doctype": "Stock Entry", "discriminator_field": "stock_entry_type", "discriminator_values": "X"})
		self.assertRaises(frappe.ValidationError, cycle.save)
		cycle.reload()
		cycle.append("members", {"member_doctype": "Work Order", "discriminator_values": "X"})
		self.assertRaises(frappe.ValidationError, cycle.save)

	def test_index_reads_members_once(self):
		index = nodes.NodeIndex(CYCLE)
		with self.assertQueryCount(0):
			index.member_filters("Stock Entry")
			index.doc_node("Stock Entry", {"purpose": "Material Transfer"})
			index.member_nodes()
