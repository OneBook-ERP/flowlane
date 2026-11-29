import json

import frappe

from flowlane.intel.design.generate import _is_configured, apply_variants, generate_tobe
from flowlane.intel.design.testing import CYCLE, TEST_COMPANY, IntelDesignTestCase

COMPANY = TEST_COMPANY


class TestGenerate(IntelDesignTestCase):
	def setUp(self):
		self.map = self.make_design()

	def _drop_field(self, name):
		frappe.delete_doc("Custom Field", name, force=True)
		frappe.db.commit()

	def _step_ids(self):
		return {
			r.name: r.step_id
			for r in frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, fields=["name", "step_id"])
		}

	def _edges(self):
		ids = self._step_ids()
		edges = {}
		for name, step_id in ids.items():
			for row in frappe.get_doc("Flowlane Map Step", name).connections:
				edges[(step_id, ids[row.to_step])] = row
		return edges

	def test_generate_creates_hierarchy_and_map(self):
		doc = frappe.get_doc("Flowlane Process Map", self.map)
		self.assertEqual(
			(doc.intel_role, doc.intel_cycle, doc.intel_company, doc.map_type, doc.direction),
			("To-Be Design", CYCLE, COMPANY, "To-Be", "Left-to-Right"),
		)
		self.assertEqual(json.loads(doc.intel_variants), ["Standard"])
		sub = frappe.get_doc("Flowlane Sub Process", doc.sub_process)
		self.assertEqual(sub.title, "To-Be Design")
		process = frappe.get_doc("Flowlane Process", sub.parent_process)
		self.assertEqual(process.process_name, "Procure to Pay")
		self.assertTrue(frappe.db.exists("Flowlane Client", process.client))

	def test_default_variant_steps(self):
		ids = set(self._step_ids().values())
		self.assertTrue({"Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"} <= ids)
		edges = self._edges()
		for pair in [
			("Material Request", "Purchase Order"),
			("Purchase Order", "Purchase Receipt"),
			("Purchase Receipt", "Purchase Invoice"),
			("Purchase Invoice", "Payment Entry"),
		]:
			self.assertEqual(edges[pair].intel_state, "Standard")
			self.assertTrue(edges[pair].intel_transition)
			self.assertTrue(frappe.db.exists("Intel Variant", edges[pair].intel_variant))

	def test_configured_only_for_user_customizations(self):
		states = {
			r.step_id: r.intel_state
			for r in frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, fields=["step_id", "intel_state"])
		}
		# Purchase Invoice: the demo PO Approval workflow (a legitimate 'Configured' signal) may exist on Purchase Order
		self.assertEqual(states["Purchase Receipt"], "Standard")
		self.assertFalse(_is_configured("Purchase Invoice"))
		field = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Purchase Invoice",
				"fieldname": "intel_test_field",
				"fieldtype": "Data",
				"label": "Intel Test",
				"is_system_generated": 0,
			}
		).insert()
		self.addCleanup(self._drop_field, field.name)
		self.assertTrue(_is_configured("Purchase Invoice"))

	def test_custom_code_edge_marks_both_steps_configured(self):
		self.assertFalse(_is_configured("Purchase Invoice"))
		self.assertFalse(_is_configured("Purchase Receipt"))
		row = {
			"doctype": "Intel Transition",
			"from_doctype": "Purchase Receipt",
			"to_doctype": "Purchase Invoice",
			"kind": "Code",
			"method": "code:fixture.make_pi:1",
			"active": 1,
		}
		core = frappe.get_doc({**row, "fingerprint": frappe.generate_hash(length=40), "is_custom_app": 0}).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "Intel Transition", {"name": core.name})
		self.assertFalse(_is_configured("Purchase Invoice"))
		custom = frappe.get_doc({**row, "fingerprint": frappe.generate_hash(length=40), "is_custom_app": 1, "method": "code:fixture.make_pi:2"})
		custom.insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "Intel Transition", {"name": custom.name})
		self.assertTrue(_is_configured("Purchase Invoice"))
		self.assertTrue(_is_configured("Purchase Receipt"))

	def test_deviation_variant_marked(self):
		apply_variants(self.map, ["Skip receipt"])
		row = self._edges()[("Purchase Order", "Purchase Invoice")]
		self.assertEqual(row.intel_state, "Deviation")
		self.assertEqual(row.label, "Skip receipt")

	def test_default_variant_applied_first(self):
		apply_variants(self.map, ["Make-to-order via MR", "Standard"])
		edges = self._edges()
		self.assertEqual(edges[("Material Request", "Purchase Order")].intel_state, "Standard")
		self.assertEqual(edges[("Sales Order", "Material Request")].intel_state, "Deviation")

	def test_generate_is_idempotent_per_scope(self):
		self.assertEqual(generate_tobe(CYCLE, COMPANY, ["Skip receipt"]), self.map)
		self.assertEqual(apply_variants(self.map, ["Standard"]), {"added_steps": 0, "added_connections": 0})

	def test_rules_and_roles_suggested(self):
		rows = frappe.get_all(
			"Intel Role Matrix Row",
			filters={"process_map": self.map, "action": "Submit", "doctype_name": "Purchase Order", "lane": "Purchase"},
		)
		self.assertTrue(rows)
		gate_rules = frappe.get_all("Intel Rule", filters={"process_map": self.map, "source": "Setting"}, pluck="plain_text")
		self.assertTrue(any(frappe.db.get_value("Intel Setting Gate", {"plain_label": t.split(" (currently")[0]}, "fieldname") == "pr_required" for t in gate_rules))

	def test_regenerate_after_archive_gets_new_map(self):
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_archived", 1)
		new = generate_tobe(CYCLE, COMPANY)
		self.assertNotEqual(new, self.map)
		self.assertEqual(frappe.db.get_value("Flowlane Process Map", new, "version_label"), f"{COMPANY} (2)")


class TestSubtypeDesign(IntelDesignTestCase):
	"""Sub-typed steps through design, regen, snapshot and the pack graph (test cycle ZTMFG, rolled back)."""

	def setUp(self):
		from flowlane.intel import test_nodes as tn
		from flowlane.intel.design.testing import company_maps, delete_maps, ensure_test_company

		self.tn = tn
		ensure_test_company()
		self.addCleanup(frappe.db.rollback)
		tn.make_mfg_cycle()
		delete_maps(company_maps(tn.MFG))
		self.map = generate_tobe(tn.MFG, COMPANY)

	def steps(self):
		return frappe.get_all(
			"Flowlane Map Step", filters={"process_map": self.map}, fields=["step_id", "step_name", "erpnext_doctype", "intel_subtype", "lane_role"], order_by="sequence asc"
		)

	def test_subtyped_steps_and_connections(self):
		tn = self.tn
		got = [(s.step_id, s.step_name, s.erpnext_doctype, s.intel_subtype, s.lane_role) for s in self.steps()]
		self.assertEqual(
			got,
			[
				(tn.WO, tn.WO, tn.WO, None, "Manufacturing"),
				(tn.SE_MTFM, "Stock Entry · Material Transfer for Manufacture", tn.SE, tn.MTFM, "Stock"),
				(tn.SE_MFG, "Stock Entry · Manufacture", tn.SE, tn.MANUFACTURE, "Manufacturing"),
			],
		)
		from flowlane.intel.signoff.snapshot import build_snapshot

		snap = build_snapshot(self.map)
		self.assertEqual({s["step_id"]: s.get("subtype") for s in snap["steps"]}, {tn.WO: None, tn.SE_MTFM: tn.MTFM, tn.SE_MFG: tn.MANUFACTURE})
		self.assertNotIn("subtype", next(s for s in snap["steps"] if s["step_id"] == tn.WO))
		self.assertEqual({(c["from"], c["to"], c["kind"]) for c in snap["connections"]}, {(tn.WO, tn.SE_MTFM, "Mapper"), (tn.SE_MTFM, tn.SE_MFG, "Mapper")})

	def test_regen_and_graphs_use_node_ids(self):
		from flowlane.intel.api import design as design_api
		from flowlane.intel.api import pack as pack_api
		from flowlane.intel.design import regen
		from flowlane.intel.signoff.snapshot import build_snapshot

		tn = self.tn
		self.assertEqual([p for p in regen.compute_proposals(self.map) if p["action"] == "add_connection"], [])
		apply_variants(self.map, ["Standard"])  # idempotent: nothing duplicated
		self.assertEqual(len(self.steps()), 3)
		m = frappe.db.get_value("Flowlane Process Map", self.map, ["name", "intel_cycle", "intel_variants"], as_dict=True)
		for graph in (design_api._graph(m, []), pack_api.snapshot_graph(build_snapshot(self.map))):
			ids = {n["id"]: n for n in graph["nodes"]}
			self.assertEqual(set(ids), {tn.WO, tn.SE_MTFM, tn.SE_MFG})
			self.assertEqual(ids[tn.SE_MFG]["label"], "Stock Entry · Manufacture")
			self.assertEqual(ids[tn.SE_MFG]["subtype"], tn.MANUFACTURE)
			self.assertEqual({(e["from"], e["to"]) for e in graph["edges"]}, {(tn.WO, tn.SE_MTFM), (tn.SE_MTFM, tn.SE_MFG)})
