import frappe
import frappe.utils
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

	def test_discriminator_field_must_exist_and_agree_across_cycles(self):
		cycle = frappe.get_doc("Intel Cycle", CYCLE)
		cycle.append("members", {"member_doctype": "Work Order", "discriminator_field": "no_such_field", "discriminator_values": "X"})
		self.assertRaises(frappe.ValidationError, cycle.save)
		other = frappe.get_doc(
			{
				"doctype": "Intel Cycle",
				"cycle_name": "ZSUB2",
				"title": "Other",
				"anchor_doctype": "Stock Entry",
				"members": [{"member_doctype": "Stock Entry", "discriminator_field": "stock_entry_type", "discriminator_values": "X"}],
			}
		)
		self.assertRaises(frappe.ValidationError, other.insert, ignore_permissions=True)
		other.members[0].discriminator_field = "purpose"  # same field as ZSUB: fine
		other.insert(ignore_permissions=True)

	def test_index_reads_members_once(self):
		index = nodes.NodeIndex(CYCLE)
		with self.assertQueryCount(0):
			index.member_filters("Stock Entry")
			index.doc_node("Stock Entry", {"purpose": "Material Transfer"})
			index.member_nodes()


MFG = "ZTMFG"
WO, SE = "Work Order", "Stock Entry"
MTFM, MANUFACTURE = "Material Transfer for Manufacture", "Manufacture"
SE_MTFM, SE_MFG = f"{SE}·{MTFM}", f"{SE}·{MANUFACTURE}"
WO_SE_METHOD = "flowlane.intel.test_nodes.make_stock_entry"


def make_mfg_cycle() -> str:
	"""Test-only manufacturing cycle (never committed): Work Order anchor, Stock Entry split by purpose, with a
	fixture Work Order -> Stock Entry transition (the real one is a header link, Plan 6 Task 3)."""
	for name in frappe.get_all("Intel Variant", filters={"cycle": MFG}, pluck="name"):
		frappe.delete_doc("Intel Variant", name, force=True)
	if frappe.db.exists("Intel Cycle", MFG):
		frappe.delete_doc("Intel Cycle", MFG, force=True)
	wo_se = wo_se_transition()
	frappe.get_doc(
		{
			"doctype": "Intel Cycle",
			"cycle_name": MFG,
			"title": "Manufacturing test",
			"anchor_doctype": WO,
			"members": [
				{"member_doctype": WO, "default_lane_hint": "Manufacturing", "is_start": 1},
				{"member_doctype": SE, "default_lane_hint": "Stock", "discriminator_field": "purpose", "discriminator_values": MTFM},
				{"member_doctype": SE, "default_lane_hint": "Manufacturing", "is_end": 1, "discriminator_field": "purpose", "discriminator_values": MANUFACTURE},
			],
		}
	).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Intel Variant",
			"cycle": MFG,
			"variant_name": "Standard",
			"is_default": 1,
			"steps": [
				{"sequence": 1, "from_doctype": WO, "to_doctype": SE, "to_subtype": MTFM, "kind": "Mapper", "method": "test_nodes.make_stock_entry"},
				{"sequence": 2, "from_doctype": SE, "from_subtype": MTFM, "to_doctype": SE, "to_subtype": MANUFACTURE, "kind": "Mapper"},
			],
		}
	).insert(ignore_permissions=True)
	return wo_se


def wo_se_transition() -> str:
	fp = "ztmfg-wo-se"
	if not frappe.db.exists("Intel Transition", fp):
		frappe.get_doc(
			{"doctype": "Intel Transition", "fingerprint": fp, "from_doctype": WO, "to_doctype": SE, "kind": "Mapper", "method": WO_SE_METHOD, "active": 1}
		).insert(ignore_permissions=True)
	return fp


def raw_doc(doctype: str, company: str, **values) -> str:
	"""Insert a bare transaction row (no controller, no validation) for link/case fixtures; rolled back by the test."""
	doc = frappe.new_doc(doctype)
	now = frappe.utils.now_datetime()
	doc.update({"company": company, "docstatus": 1, "creation": now, "modified": now, **values})
	doc.name = f"ZT-{frappe.generate_hash(length=8)}"
	doc.db_insert()
	return doc.name
