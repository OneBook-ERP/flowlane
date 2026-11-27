import json

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.api import design
from flowlane.intel.design.generate import generate_tobe
from flowlane.intel.design.guard import intel_write
from flowlane.intel.design.regen import compute_proposals

CYCLE = "P2P"
COMPANY = "Demo Trading Co"
SKIP = "Skip receipt"
APPROVER = "intel-approver-test@example.com"
PAIR = ("Purchase Order", "Purchase Invoice")


class TestDesignApi(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(self._cleanup)
		self.map = generate_tobe(CYCLE, COMPANY)

	def _has(self, name):
		return bool(frappe.db.exists("Intel Variant", {"cycle": CYCLE, "variant_name": name}))

	def _cleanup(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		maps = frappe.get_all("Flowlane Process Map", filters={"intel_cycle": CYCLE, "intel_company": COMPANY}, pluck="name")
		with intel_write():
			for doctype in ("Intel Gap", "Intel Rule", "Intel Role Matrix Row", "Intel Scope Item", "Flowlane Map Step"):
				for name in frappe.get_all(doctype, filters={"process_map": ["in", maps]}, pluck="name"):
					frappe.delete_doc(doctype, name, force=True, ignore_missing=True)
			for name in maps:
				frappe.delete_doc("Flowlane Process Map", name, force=True, ignore_missing=True)
		if frappe.db.exists("User", APPROVER):
			frappe.delete_doc("User", APPROVER, force=True)
		frappe.db.commit()

	def _step(self, doctype):
		return frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": doctype})

	def _node(self, doctype):
		return next(n for n in design.get_design(self.map)["graph"]["nodes"] if n["id"] == doctype)

	def _skip_variant(self):
		self.assertTrue(self._has(SKIP), "seed variant missing")
		design.set_variants(self.map, ["Standard", SKIP])
		design.apply_proposals(self.map, [p["id"] for p in compute_proposals(self.map) if p["action"] == "add_connection"])

	def _edge(self, pair):
		return next((e for e in design.get_design(self.map)["graph"]["edges"] if (e["from"], e["to"]) == pair), None)

	def test_get_design_shape(self):
		self._skip_variant()
		data = design.get_design(self.map)
		steps = frappe.db.count("Flowlane Map Step", {"process_map": self.map})
		conns = sum(len(frappe.get_doc("Flowlane Map Step", s).connections) for s in frappe.get_all("Flowlane Map Step", filters={"process_map": self.map}, pluck="name"))
		graph = data["graph"]
		self.assertEqual(len(graph["nodes"]), steps)
		self.assertEqual(len(graph["edges"]), conns)
		for key in ("lanes", "nodes", "edges", "stubs", "related", "variants", "notes"):
			self.assertIn(key, graph)
		for edge in graph["edges"]:
			self.assertTrue(edge["in_variant"])
			self.assertIn(edge["from"], {n["id"] for n in graph["nodes"]})
		self.assertEqual(data["summary"]["deviations"], 1)
		self.assertTrue(data["summary"]["text"].startswith("Standard P2P + 1 deviation + 0 gaps + "))
		self.assertEqual(data["variants_selected"], ["Standard", SKIP])
		self.assertTrue(data["can_write"])

	def test_gap_crud_marks_step_gap_state(self):
		before = self._node("Purchase Order")["intel_state"]
		self.assertNotEqual(before, "Gap")
		gap = design.save_gap(
			{"process_map": self.map, "map_step": self._step("Purchase Order"), "gap_type": "Other", "title": "G", "acceptance_test": "ok"}
		)
		node = self._node("Purchase Order")
		self.assertEqual((node["intel_state"], node["gap_count"]), ("Gap", 1))
		self.assertEqual(design.get_design(self.map)["summary"]["gaps_open"], 1)
		design.save_gap(
			{"name": gap["name"], "status": "Verified", "owner_user": "Administrator", "verified_by": "Administrator", "verified_on": "2026-01-01 10:00:00", "evidence": "e"}
		)
		self.assertEqual(self._node("Purchase Order")["intel_state"], before)
		design.delete_gap(gap["name"])
		self.assertFalse(frappe.db.exists("Intel Gap", gap["name"]))

	def test_rule_role_scope_crud(self):
		rule = design.save_rule({"process_map": self.map, "plain_text": "PO over 1L needs approval", "source": "Consultant"})
		role = design.save_role_row({"process_map": self.map, "lane": "Quality", "doctype_name": "Purchase Order", "action": "Create"})
		scope = design.save_scope({"process_map": self.map, "kind": "Assumption", "text": "A"})
		data = design.get_design(self.map)
		self.assertIn(rule["name"], [r.name for r in data["rules"]])
		self.assertIn(scope["name"], [r.name for r in data["scope"]])
		design.save_rule({"name": rule["name"], "plain_text": "changed"})
		self.assertEqual(frappe.db.get_value("Intel Rule", rule["name"], "plain_text"), "changed")
		for fn, row in ((design.delete_rule, rule), (design.delete_role_row, role), (design.delete_scope, scope)):
			fn(row["name"])
		with self.assertRaises(frappe.ValidationError):
			design.save_rule({"process_map": "nonexistent", "plain_text": "x", "source": "Consultant"})

	def test_manual_step(self):
		name = design.add_manual_step(self.map, "Vendor call", "Purchase", "Purchase Order")
		step = frappe.get_doc("Flowlane Map Step", name)
		self.assertEqual((step.intel_state, step.node_type), ("Manual", "Process/Task"))
		graph = design.get_design(self.map)["graph"]
		node = next(n for n in graph["nodes"] if n["step"] == name)
		self.assertTrue(node["id"].startswith("manual:"))
		edge = next(e for e in graph["edges"] if e["to"] == node["id"])
		self.assertEqual((edge["from"], edge["intel_state"], edge["kind"]), ("Purchase Order", "Manual", "Manual"))
		loose = design.add_manual_step(self.map, "Standalone", "Purchase", None)
		self.assertTrue(frappe.db.exists("Flowlane Map Step", loose))

	def test_connection_edit_and_delete(self):
		self._skip_variant()
		edge = self._edge(PAIR)
		self.assertEqual(edge["intel_state"], "Deviation")
		design.update_connection(self.map, edge["id"], label="renamed")
		self.assertFalse(frappe.db.get_value("Flowlane Step Connection", edge["id"], "intel_override"))
		design.update_connection(self.map, edge["id"], to_step=self._step("Purchase Receipt"))
		self.assertTrue(frappe.db.get_value("Flowlane Step Connection", edge["id"], "intel_override"))
		design.delete_connection(self.map, edge["id"])
		self.assertFalse(frappe.db.exists("Flowlane Step Connection", edge["id"]))
		# an overridden connection is not managed, so it is not suppressed
		self.assertEqual(json.loads(frappe.db.get_value("Flowlane Process Map", self.map, "intel_suppressed") or "[]"), [])

	def test_delete_managed_connection_is_suppressed(self):
		self._skip_variant()
		edge = self._edge(PAIR)
		design.delete_connection(self.map, edge["id"])
		self.assertIsNone(self._edge(PAIR))
		self.assertEqual([p for p in design.get_design(self.map)["proposals"] if (p["from"], p["to"]) == PAIR], [])

	def test_designs_listing_variants_and_clone_guard(self):
		listed = [d for d in design.list_designs()["designs"] if d["map"] == self.map]
		self.assertEqual(len(listed), 1)
		self.assertEqual(set(listed[0]["counts"]), {"deviations", "gaps_open", "rules", "roles"})
		with self.assertRaises(frappe.ValidationError):
			design.set_variants(self.map, ["No such variant"])
		self.assertEqual(design.create_design(CYCLE, COMPANY, None), self.map)

	def test_permissions(self):
		frappe.get_doc({"doctype": "User", "email": APPROVER, "first_name": "Approver", "send_welcome_email": 0, "roles": [{"role": "Intel Approver"}]}).insert(ignore_permissions=True)
		frappe.set_user(APPROVER)
		self.assertEqual(design.get_design(self.map)["map"], self.map)
		self.assertFalse(design.get_design(self.map)["can_write"])
		self.assertFalse(design.list_designs()["can_write"])
		with self.assertRaises(frappe.PermissionError):
			design.save_gap({"process_map": self.map, "gap_type": "Other", "title": "x", "acceptance_test": "y"})
		with self.assertRaises(frappe.PermissionError):
			design.delete_connection(self.map, "x")
		with self.assertRaises(frappe.PermissionError):
			design.create_design(CYCLE, COMPANY, None)
		frappe.set_user("Administrator")

	def test_manual_sequence_is_max_plus_one(self):
		top = design._max_sequence(self.map)
		frappe.db.set_value("Flowlane Map Step", self._step("Purchase Order"), "sequence", top + 5)
		name = design.add_manual_step(self.map, "After gap", "Purchase", None)
		self.assertEqual(frappe.db.get_value("Flowlane Map Step", name, "sequence"), top + 6)

	def test_self_connection_rejected_and_manual_ids_unique(self):
		edge = next(e for e in design.get_design(self.map)["graph"]["edges"] if e["from"] == "Purchase Order")
		with self.assertRaises(frappe.ValidationError):
			design.update_connection(self.map, edge["id"], to_step=self._step("Purchase Order"))
		first = design.add_manual_step(self.map, "One", "Purchase", None)
		second = design.add_manual_step(self.map, "Two", "Purchase", None)
		frappe.db.set_value("Flowlane Map Step", first, "erpnext_doctype", "Purchase Order")
		frappe.db.set_value("Flowlane Map Step", second, "erpnext_doctype", "Purchase Order")
		ids = [n["id"] for n in design.get_design(self.map)["graph"]["nodes"]]
		self.assertEqual(len(ids), len(set(ids)))
