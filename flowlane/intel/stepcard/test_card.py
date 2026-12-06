import json

import frappe

from flowlane.intel import nodes
from flowlane.intel.api.stepcard import get_step_card
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff.diff import diff_snapshots
from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, lane_hashes, lane_slices
from flowlane.intel.stepcard import card

PO = "Purchase Order"


def _walk(obj):
	if isinstance(obj, dict):
		for k, v in obj.items():
			yield k
			yield from _walk(v)
	elif isinstance(obj, list):
		for v in obj:
			yield from _walk(v)


class TestStepCard(IntelDesignTestCase):
	def test_card_sections(self):
		c = card.get_card(PO)
		for key in ("who", "fields", "naming", "rules", "buttons", "dynamic", "notifications", "assignments", "print_formats", "customisations", "notes"):
			self.assertIn(key, c)
		self.assertTrue(any(f["fieldname"] == "supplier" and f.get("mandatory") for f in c["fields"]))
		self.assertTrue(any(r["kind"] == "Python" for r in c["rules"]))
		self.assertTrue(any(b["label"] == "Purchase Receipt" for b in c["buttons"]))
		self.assertTrue(all(i["origin"] != "Standard" for i in c["customisations"]))
		if c["who"]["workflow"]:
			self.assertIn("Workflow", {i["kind"] for i in c["customisations"]})

	def test_cache_invalidated_by_config_change(self):
		frappe.db.savepoint("stepcard_card")
		try:
			before = card.stamp(PO)
			self.assertEqual(before, card.stamp(PO))
			frappe.get_doc(
				{
					"doctype": "Property Setter",
					"doctype_or_field": "DocField",
					"doc_type": PO,
					"field_name": "order_confirmation_no",
					"property": "reqd",
					"property_type": "Check",
					"value": "1",
					"is_system_generated": 0,
				}
			).insert(ignore_permissions=True)
			frappe.clear_cache(doctype=PO)
			self.assertNotEqual(before, card.stamp(PO))
			field = next(f for f in card.get_card(PO)["fields"] if f["fieldname"] == "order_confirmation_no")
			self.assertEqual(field["changes"][0]["to"], "1")
			self.assertIn("order_confirmation_no: reqd 0 → 1", {i["label"] for i in card.get_card(PO)["customisations"]})
		finally:
			frappe.db.rollback(save_point="stepcard_card")
			frappe.clear_cache(doctype=PO)

	def test_subtype_node_scopes_items(self):
		fake = {
			"fields": [
				{"key": "a", "depends_on": 'eval:doc.purpose=="Manufacture"'},
				{"key": "b", "depends_on": "eval:doc.purpose=='Material Transfer'"},
				{"key": "c", "depends_on": "eval:doc.purpose=='Material Transfer for Manufacture'"},
				{"key": "d", "label": "plain"},
			]
		}
		card._scope_items(fake, "Material Transfer", ["Manufacture", "Material Transfer for Manufacture"])
		self.assertEqual([f.get("scope") for f in fake["fields"]], ["other", "this", "other", None])
		cycle = next(
			(c for c in ("MFG", "INV") if nodes.discriminator(c, "Stock Entry")[0]),
			None,
		)
		if cycle:
			field, values = nodes.discriminator(cycle, "Stock Entry")
			node = nodes.node_id("Stock Entry", values[0])
			got = card.node_card(cycle, node)
			self.assertEqual(got["focus"], {"field": field, "value": values[0]})
			self.assertTrue(got["who"]["lane"])

	def test_existing_pack_hashes_unchanged(self):
		packs = frappe.get_all("Intel Signed Pack", fields=["name", "snapshot", "content_hash", "lane_hashes"])
		if not packs:
			self.skipTest("no signed packs on this site")
		for p in packs:
			snap = json.loads(p.snapshot)
			self.assertEqual(content_hash(snap), p.content_hash, p.name)
			if "step_cards" not in snap:
				self.assertEqual(lane_hashes(snap), json.loads(p.lane_hashes), p.name)

	def test_schema1_lane_slices_unchanged(self):
		snap = {
			"steps": [{"step_id": "A", "lane": "Purchase", "name": "A", "doctype": PO, "intel_state": "Standard"}],
			"connections": [],
			"rules": [],
			"roles": [],
			"gaps": [],
			"scope": [],
		}
		self.assertEqual(set(lane_slices(snap)["Purchase"]), {"steps", "connections", "rules", "gaps", "roles"})
		with_cards = {**snap, "schema": 2, "step_cards": {"A": {"doctype": PO}}}
		self.assertEqual(lane_slices(with_cards)["Purchase"]["step_cards"], {"A": {"doctype": PO}})
		self.assertNotEqual(lane_hashes(snap)["Purchase"], lane_hashes(with_cards)["Purchase"])
		self.assertEqual(lane_hashes(snap)["Overall"], lane_hashes(with_cards)["Overall"])

	def test_new_snapshot_has_frozen_cards(self):
		snap = build_snapshot(self.make_design())
		self.assertEqual(snap["schema"], 2)
		po_step = next(s["step_id"] for s in snap["steps"] if s["doctype"] == PO)
		frozen = snap["step_cards"][po_step]
		self.assertEqual(frozen["doctype"], PO)
		self.assertTrue(any(f["fieldname"] == "supplier" for f in frozen["fields"]))
		keys = set(_walk(snap["step_cards"]))
		self.assertNotIn("modified", keys)
		self.assertNotIn("line", keys)
		self.assertFalse(any(r["origin"] == "Standard" for r in frozen["rules"]))
		lane = next(s["lane"] for s in snap["steps"] if s["step_id"] == po_step)
		self.assertIn(po_step, lane_slices(snap)[lane]["step_cards"])

	def test_diff_reports_step_card_changes(self):
		steps = [{"step_id": "PO", "lane": "Purchase", "name": "PO", "doctype": PO, "intel_state": "Standard"}]
		base = {"steps": steps, "connections": [], "rules": [], "roles": [], "gaps": [], "scope": []}
		field = {"fieldname": "custom_capex", "label": "Capex", "origin": "Configured"}
		old = {**base, "step_cards": {"PO": {"doctype": PO, "fields": []}}}
		new = {**base, "step_cards": {"PO": {"doctype": PO, "fields": [field]}}}
		d = diff_snapshots(old, new)
		self.assertEqual(d["step_cards"], {"PO": {"added": ["fields: Capex"], "removed": []}})
		self.assertEqual(d["changed_lanes"], ["Purchase"])
		self.assertNotIn("step_cards", diff_snapshots(base, new))  # a schema-1 predecessor has nothing to compare

	def test_api_requires_read(self):
		self.assertEqual(get_step_card("P2P", PO)["doctype"], PO)
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				get_step_card("P2P", PO)
		finally:
			frappe.set_user("Administrator")
