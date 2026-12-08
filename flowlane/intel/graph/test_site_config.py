from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.graph import site_config


class TestSiteConfig(IntegrationTestCase):
	def test_lane_resolution_order(self):
		po = site_config.lane_for("Purchase Order", "Purchase")
		self.assertEqual(po["source"], "submit")
		self.assertTrue(po["roles"])
		self.assertNotIn("System Manager", po["roles"])
		self.assertEqual(po["lane"], "Purchase")
		self.assertEqual(site_config.lane_for("Purchase Receipt", "Stock")["lane"], "Stock")
		self.assertEqual(site_config.role_family("Stock Master Manager"), "Stock")
		self.assertEqual(site_config.role_family("Accounts User"), "Accounts")

		def roles(doctype, perm):
			return ["Clerk", "Store Keeper"] if perm == "create" else []

		with patch.object(site_config, "_roles_with_perm", roles):
			created = site_config.lane_for("X", "Store Keeper")
		self.assertEqual((created["source"], created["lane"]), ("create", "Store Keeper"))

		with patch.object(site_config, "_roles_with_perm", lambda *a: []):
			hinted = site_config.lane_for("X", "Accounts")
			bare = site_config.lane_for("X", None)
		self.assertEqual((hinted["source"], hinted["lane"]), ("hint", "Accounts"))
		self.assertEqual(bare["lane"], "Unassigned")

	def test_workflow_condition_parsing(self):
		self._make_workflow()
		transitions = site_config.workflows_for("Purchase Order")[0]["transitions"]
		by_action = {t["action"]: t for t in transitions}
		big = by_action["Approve Big"]
		self.assertTrue(big["machine_checkable"])
		self.assertEqual(big["parsed"], {"field": "grand_total", "op": ">", "value": 50000})
		self.assertTrue(big["plain"])
		other = by_action["Approve Any"]
		self.assertFalse(other["machine_checkable"])
		self.assertIsNone(other["plain"])
		self.assertIsNone(other["parsed"])

	def test_markers_shape(self):
		markers = site_config.markers_for("Purchase Order")
		self.assertEqual(
			set(markers),
			{"custom_fields", "property_setters", "server_scripts", "client_scripts", "print_formats", "doc_events"},
		)

	def _make_workflow(self):
		# A Workflow on a DocType without its workflow_state field creates that field (DDL): never here (N-m5, R167).
		had_field = frappe.db.exists("Custom Field", "Purchase Order-workflow_state")
		if not had_field:
			self.skipTest("Purchase Order has no workflow_state field: creating it would run DDL")
		# inserting an active workflow deactivates the others on Purchase Order, and its DDL commits that: restore them
		active = frappe.get_all("Workflow", filters={"document_type": "Purchase Order", "is_active": 1}, pluck="name")
		self.addCleanup(self._remove_workflow, had_field, active)
		created_states = []
		for state in ("Pending", "Approved"):
			if not frappe.db.exists("Workflow State", state):
				frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert()
				created_states.append(state)
		self.addCleanup(self._remove_states, created_states)
		for action in ("Approve Big", "Approve Any"):
			if not frappe.db.exists("Workflow Action Master", action):
				frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert()
		frappe.get_doc(
			{
				"doctype": "Workflow",
				"workflow_name": "Intel Test PO Flow",
				"document_type": "Purchase Order",
				"is_active": 1,
				"workflow_state_field": "workflow_state",
				"states": [
					{"state": "Pending", "doc_status": "0", "allow_edit": "All"},
					{"state": "Approved", "doc_status": "0", "allow_edit": "All"},
				],
				"transitions": [
					{
						"state": "Pending",
						"action": "Approve Big",
						"next_state": "Approved",
						"allowed": "All",
						"condition": "doc.grand_total > 50000",
					},
					{
						"state": "Pending",
						"action": "Approve Any",
						"next_state": "Approved",
						"allowed": "All",
						"condition": "frappe.session.user in get_approvers(doc)",
					},
				],
			}
		).insert(ignore_permissions=True)

	def _remove_workflow(self, had_field, active=()):
		frappe.db.rollback()
		frappe.delete_doc("Workflow", "Intel Test PO Flow", force=True, ignore_missing=True)
		for name in active:
			frappe.db.set_value("Workflow", name, "is_active", 1, update_modified=False)
		frappe.clear_cache(doctype="Purchase Order")
		for action in ("Approve Big", "Approve Any"):
			frappe.delete_doc("Workflow Action Master", action, force=True, ignore_missing=True)
		frappe.db.commit()

	def _remove_states(self, states):
		for state in states:
			frappe.delete_doc("Workflow State", state, force=True, ignore_missing=True)
		frappe.db.commit()

	def test_gate_with_bogus_fieldname_reads_none(self):
		gate = frappe.get_doc(
			{
				"doctype": "Intel Setting Gate",
				"settings_doctype": "Buying Settings",
				"fieldname": "no_such_field_xyz",
				"value": "Yes",
				"effect": "Opens",
				"from_doctype": "Purchase Order",
				"to_doctype": "Purchase Receipt",
				"plain_label": "bogus",
			}
		).insert(ignore_permissions=True)

		def cleanup():
			# other tests in this class commit (DDL), so rollback alone would leak the row
			frappe.delete_doc("Intel Setting Gate", gate.name, force=True, ignore_missing=True)
			frappe.db.commit()

		self.addCleanup(cleanup)
		gates = [g for g in site_config.gate_states("P2P") if g["plain_label"] == "bogus"]
		self.assertEqual(len(gates), 1)
		self.assertIsNone(gates[0]["current_value"])
		self.assertIsNone(gates[0]["open"])

	def test_lane_roles_follow_custom_docperm_replacement(self):
		before = site_config.lane_for("Purchase Order", "Purchase")
		self.assertIn("Purchase Manager", before["roles"])
		perm = frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": "Purchase Order",
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": "Stock User",
				"permlevel": 0,
				"read": 1,
				"create": 1,
				"submit": 1,
			}
		).insert(ignore_permissions=True)

		def cleanup():
			frappe.delete_doc("Custom DocPerm", perm.name, force=True, ignore_missing=True)
			frappe.db.commit()
			frappe.clear_cache(doctype="Purchase Order")

		self.addCleanup(cleanup)
		frappe.clear_cache(doctype="Purchase Order")
		after = site_config.lane_for("Purchase Order", "Purchase")
		self.assertEqual(after["roles"], ["Stock User"])
