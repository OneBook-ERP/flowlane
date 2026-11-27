import json

import frappe

from flowlane.intel.design.guard import intel_write
from flowlane.intel.design.regen import apply_proposals, compute_proposals, mark_override, suppress
from flowlane.intel.design.testing import CYCLE, IntelDesignTestCase

SKIP = ("Purchase Order", "Purchase Invoice")
FIRST = ("Material Request", "Purchase Order")


class TestRegen(IntelDesignTestCase):
	def setUp(self):
		self.map = self.make_design()

	def _select(self, names):
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_variants", json.dumps(names))

	def _step(self, doctype):
		return frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": doctype})

	def _edge(self, pair):
		source, target = self._step(pair[0]), self._step(pair[1])
		if not (source and target):
			return None
		rows = frappe.get_doc("Flowlane Map Step", source).connections
		return next((r for r in rows if r.to_step == target), None)

	def _actions(self, action):
		return [p for p in compute_proposals(self.map) if p["action"] == action]

	def _gap(self, doctype):
		frappe.get_doc(
			{
				"doctype": "Intel Gap",
				"process_map": self.map,
				"map_step": self._step(doctype),
				"gap_type": "Other",
				"title": "G",
				"acceptance_test": "works",
			}
		).insert()

	def _deviate(self):
		self._select(["Standard", "Skip receipt"])
		(proposal,) = [p for p in self._actions("add_connection") if (p["from"], p["to"]) == SKIP]
		apply_proposals(self.map, [proposal["id"]])
		self._select(["Standard"])

	def test_no_proposals_when_in_sync(self):
		self.assertEqual(compute_proposals(self.map), [])

	def test_add_proposal_after_variant_selected(self):
		self._select(["Standard", "Skip receipt"])
		(proposal,) = [p for p in self._actions("add_connection") if (p["from"], p["to"]) == SKIP]
		self.assertEqual(proposal["id"], [p for p in compute_proposals(self.map) if p["from"] == SKIP[0] and p["to"] == SKIP[1]][0]["id"])
		self.assertIsNone(self._edge(SKIP))
		apply_proposals(self.map, [proposal["id"]])
		self.assertEqual(self._edge(SKIP).intel_state, "Deviation")

	def test_inactive_transition_proposed_not_deleted(self):
		row = self._edge(FIRST)
		self._deactivate(row)
		(proposal,) = [p for p in self._actions("unavailable") if (p["from"], p["to"]) == FIRST]
		self.assertTrue(self._edge(FIRST))
		apply_proposals(self.map, [proposal["id"]])
		self.assertTrue(self._edge(FIRST).label.endswith("(not available on this version)"))
		self.assertEqual([p for p in self._actions("unavailable") if (p["from"], p["to"]) == FIRST], [])

	def test_overridden_connection_untouched(self):
		row = self._edge(FIRST)
		self._deactivate(row)
		mark_override(row.name)
		self.assertEqual([p for p in compute_proposals(self.map) if (p["from"], p["to"]) == FIRST], [])
		self._select([])
		self.assertEqual([p for p in compute_proposals(self.map) if (p["from"], p["to"]) == FIRST], [])

	def test_manual_connection_untouched(self):
		row = self._edge(FIRST)
		frappe.db.set_value("Flowlane Step Connection", row.name, "intel_state", "Manual")
		self._select([])
		self.assertEqual([p for p in compute_proposals(self.map) if (p["from"], p["to"]) == FIRST], [])

	def test_deselect_variant_keeps_gapped_steps(self):
		self._deviate()
		self._gap("Purchase Invoice")
		(proposal,) = [p for p in self._actions("remove_variant_connection") if (p["from"], p["to"]) == SKIP]
		self.assertEqual(proposal["reason"], "has gaps — kept")
		apply_proposals(self.map, [proposal["id"]])
		self.assertTrue(self._edge(SKIP))
		self.assertTrue(self._step("Purchase Invoice"))

	def test_deselect_variant_removes_connection_only(self):
		self._deviate()
		(proposal,) = [p for p in self._actions("remove_variant_connection") if (p["from"], p["to"]) == SKIP]
		apply_proposals(self.map, [proposal["id"]])
		self.assertIsNone(self._edge(SKIP))
		self.assertTrue(self._step("Purchase Order") and self._step("Purchase Invoice"))

	def test_apply_only_selected_ids(self):
		self._select(["Standard", "Skip receipt", "Make-to-order via MR"])
		proposals = self._actions("add_connection")
		self.assertGreater(len(proposals), 1)
		apply_proposals(self.map, [proposals[0]["id"]])
		remaining = {p["id"] for p in self._actions("add_connection")}
		self.assertNotIn(proposals[0]["id"], remaining)
		self.assertEqual(remaining, {p["id"] for p in proposals[1:]})

	def test_apply_unknown_id_is_noop(self):
		self._select(["Standard", "Skip receipt"])
		counts = apply_proposals(self.map, ["nope"])
		self.assertEqual(sum(counts.values()), 0)
		self.assertIsNone(self._edge(SKIP))

	def test_suppressed_add_not_proposed(self):
		self._select(["Standard", "Skip receipt"])
		(proposal,) = [p for p in self._actions("add_connection") if (p["from"], p["to"]) == SKIP]
		suppress(self.map, SKIP[0], SKIP[1], proposal["variant"])
		suppress(self.map, SKIP[0], SKIP[1], proposal["variant"])
		self.assertEqual([p for p in self._actions("add_connection") if (p["from"], p["to"]) == SKIP], [])
		self.assertEqual(len(json.loads(frappe.db.get_value("Flowlane Process Map", self.map, "intel_suppressed"))), 1)

	def test_manual_row_on_same_pair_never_touched(self):
		managed = self._edge(FIRST)
		source = frappe.get_doc("Flowlane Map Step", self._step(FIRST[0]))
		manual = {"to_step": managed.to_step, "intel_state": "Manual", "intel_variant": managed.intel_variant, "label": "mine"}
		source.set("connections", [manual] + [r.as_dict() for r in source.connections])
		with intel_write():
			source.save(ignore_permissions=True)
		self._deactivate(managed)
		(proposal,) = [p for p in self._actions("unavailable") if (p["from"], p["to"]) == FIRST]
		apply_proposals(self.map, [proposal["id"]])
		self._select([])
		(removal,) = [p for p in self._actions("remove_variant_connection") if (p["from"], p["to"]) == FIRST]
		apply_proposals(self.map, [removal["id"]])
		rows = frappe.get_doc("Flowlane Map Step", source.name).connections
		self.assertEqual([(r.intel_state, r.label) for r in rows if r.to_step == managed.to_step], [("Manual", "mine")])

	def test_suppressed_start_edge_not_proposed(self):
		self._select(["Standard", "Direct PO"])
		(proposal,) = [p for p in self._actions("add_connection") if p["from"] == "START"]
		suppress(self.map, "__new__", proposal["to"], proposal["variant"])
		self.assertEqual([p for p in self._actions("add_connection") if p["from"] == "START"], [])

	def _deactivate(self, row):
		"""Deactivate every transition on the row's (from, to, kind): several (Mapper + Link) can serve one path."""
		old = frappe.db.get_value("Intel Transition", row.intel_transition, ["from_doctype", "to_doctype", "kind"], as_dict=True)
		for name in frappe.get_all("Intel Transition", filters=old, pluck="name"):
			frappe.db.set_value("Intel Transition", name, "active", 0)

	def _replace_transition(self, row):
		"""Deactivate the row's transition and add an active twin for the same (from, to, kind); returns the twin's name."""
		old = frappe.get_doc("Intel Transition", row.intel_transition)
		frappe.db.set_value("Intel Transition", old.name, "active", 0)
		twin = frappe.copy_doc(old)
		twin.fingerprint = f"{old.fingerprint}-v2"
		twin.method = f"{old.method}_v2"
		twin.active = 1
		twin.insert(ignore_permissions=True)
		return twin.name

	def test_relink_when_active_replacement_exists(self):
		row = self._edge(FIRST)
		twin = self._replace_transition(row)
		self.assertEqual([p for p in self._actions("unavailable") if (p["from"], p["to"]) == FIRST], [])
		(proposal,) = [p for p in self._actions("relink") if (p["from"], p["to"]) == FIRST]
		self.assertEqual(proposal["transition"], twin)
		apply_proposals(self.map, [proposal["id"]])
		fresh = self._edge(FIRST)
		self.assertEqual(fresh.intel_transition, twin)
		self.assertFalse((fresh.label or "").endswith("(not available on this version)"))
		self.assertEqual(compute_proposals(self.map), [])

	def test_relink_clears_unavailable_label(self):
		row = self._edge(FIRST)
		self._deactivate(row)
		(unavailable,) = [p for p in self._actions("unavailable") if (p["from"], p["to"]) == FIRST]
		apply_proposals(self.map, [unavailable["id"]])
		self.assertTrue(self._edge(FIRST).label.endswith("(not available on this version)"))
		twin = self._replace_transition(row)
		(proposal,) = [p for p in self._actions("relink") if (p["from"], p["to"]) == FIRST]
		apply_proposals(self.map, [proposal["id"]])
		fresh = self._edge(FIRST)
		self.assertEqual(fresh.intel_transition, twin)
		self.assertFalse(fresh.label)
