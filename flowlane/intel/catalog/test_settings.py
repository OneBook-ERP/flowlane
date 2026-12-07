"""Settings inventory (Plan 13 Task 2): verified against the site meta, choices with reasons, AUTO current values."""

import frappe

from flowlane.intel.api import register as api
from flowlane.intel.catalog import onebook, settings
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, lane_slices

PO_REQUIRED = "P2P:Buying Settings.po_required"
SAME_RATE = "P2P:Buying Settings.maintain_same_rate"


class TestSettingsInventory(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		onebook.ensure_onebook_catalog()
		self.map = self.make_design()

	def test_setting_items_exist_on_site(self):
		items = frappe.get_all("Intel Setting Item", filters={"cycle": ["in", ["P2P", "O2C"]], "retired": 0}, fields=["*"])
		self.assertGreaterEqual(len([i for i in items if i.cycle == "P2P"]), 14)
		self.assertGreaterEqual(len([i for i in items if i.cycle == "O2C"]), 14)
		for i in items:
			df = frappe.get_meta(i.settings_doctype).get_field(i.fieldname)
			self.assertIsNotNone(df, i.setting_key)
			self.assertEqual(df.fieldtype, i.fieldtype, i.setting_key)
			if df.fieldtype == "Select":
				self.assertIn(i.recommended_value, [o for o in df.options.split("\n") if o], i.setting_key)
			if df.fieldtype == "Check":
				self.assertIn(i.recommended_value, ("0", "1"), i.setting_key)
			if df.fieldtype == "Link" and i.recommended_value:
				self.assertTrue(frappe.db.exists(df.options, i.recommended_value), i.setting_key)
			self.assertTrue(i.flow_effect and i.recommendation_reason, i.setting_key)
		gated = {i.setting_key for i in items if i.gate}
		self.assertEqual(gated, {PO_REQUIRED, "P2P:Buying Settings.pr_required", "O2C:Selling Settings.so_required", "O2C:Selling Settings.dn_required"})

	def test_missing_setting_field_skipped_with_note(self):
		rows = [
			{"cycle": "P2P", "settings_doctype": "Buying Settings", "fieldname": "no_such_field", "recommended_value": "1"},
			{"cycle": "P2P", "settings_doctype": "Buying Settings", "fieldname": "po_required", "recommended_value": "Maybe"},
		]
		out = settings.load_items(rows, "16.1")
		self.assertEqual(out["count"], 0)
		self.assertIn("Buying Settings.no_such_field is not on this site", out["skipped"][0])
		self.assertIn("Maybe is not one of No, Yes", out["skipped"][1])
		self.assertFalse(frappe.db.exists("Intel Setting Item", "P2P:Buying Settings.no_such_field"))

	def test_setting_choice_needs_reason(self):
		item = frappe.get_doc("Intel Setting Item", PO_REQUIRED).as_dict()
		settings.check_choice(item, "Yes", None)  # the recommendation needs no reason
		with self.assertRaises(frappe.ValidationError):
			settings.check_choice(item, "No", "")
		with self.assertRaises(frappe.ValidationError):
			settings.check_choice(item, "Perhaps", "because")
		settings.check_choice(item, "No", "Counter purchases")
		with self.assertRaises(frappe.ValidationError):
			api.save_setting_choice({"process_map": self.map, "setting_item": PO_REQUIRED, "chosen_value": "No"})
		saved = api.save_setting_choice({"process_map": self.map, "setting_item": PO_REQUIRED, "chosen_value": "No", "reason": "  Petty  cash buys "})
		self.assertEqual((saved["recommended_value"], saved["reason"], saved["decided_by"]), ("Yes", "Petty cash buys", "Administrator"))
		with self.assertRaises(frappe.ValidationError):  # one choice per setting and design
			api.save_setting_choice({"process_map": self.map, "setting_item": PO_REQUIRED, "chosen_value": "Yes"})
		api.save_setting_choice({"name": saved["name"], "chosen_value": "Yes"})  # back to the recommendation: no reason needed
		moved = frappe.get_doc("Intel Setting Choice", saved["name"])
		moved.setting_item = SAME_RATE
		with self.assertRaises(frappe.ValidationError):  # a choice never moves to another setting
			moved.save()
		with self.assertRaises(frappe.ValidationError):  # O2C settings are not P2P choices
			api.save_setting_choice({"process_map": self.map, "setting_item": "O2C:Selling Settings.so_required", "chosen_value": "Yes"})

	def test_inventory_reads_current_value(self):
		frappe.db.set_single_value("Buying Settings", "maintain_same_rate", 0)
		row = next(r for r in api.get_settings(self.map)["rows"] if r["setting_key"] == SAME_RATE)
		self.assertEqual((row["current_value"], row["recommended_value"], row["chosen_value"]), ("0", "1", None))
		self.assertEqual(row["origin"], "Standard")
		self.assertEqual(row["value_origin"], "Standard")  # 0 is the shipped default
		self.assertEqual(settings.draft_choices(self.map), len(api.get_settings(self.map)["rows"]))
		self.assertEqual(settings.draft_choices(self.map), 0)  # idempotent
		row = next(r for r in api.get_settings(self.map)["rows"] if r["setting_key"] == SAME_RATE)
		self.assertEqual((row["chosen_value"], row["deviates"], row["site_differs"], row["decided_by"]), ("1", False, True, None))
		frappe.db.set_single_value("Buying Settings", "maintain_same_rate", 1)
		row = next(r for r in api.get_settings(self.map)["rows"] if r["setting_key"] == SAME_RATE)
		self.assertEqual((row["current_value"], row["value_origin"]), ("1", "Configured via Buying Settings"))

	def test_snapshot_settings_without_current_value(self):
		settings.draft_choices(self.map)
		choice = frappe.db.get_value("Intel Setting Choice", {"process_map": self.map, "setting_item": PO_REQUIRED})
		api.save_setting_choice({"name": choice, "chosen_value": "No", "reason": "Petty cash buys"})
		snap = build_snapshot(self.map, schema=5)
		self.assertTrue(all(set(r) == {"setting", "chosen_value", "recommended_value", "reason"} for r in snap["settings"]))
		self.assertIn({"setting": PO_REQUIRED, "chosen_value": "No", "recommended_value": "Yes", "reason": "Petty cash buys"}, snap["settings"])
		self.assertEqual(lane_slices(snap)["Overall"]["settings"], snap["settings"])
		before = content_hash(snap)
		current = frappe.db.get_single_value("Buying Settings", "maintain_same_rate")
		frappe.db.set_single_value("Buying Settings", "maintain_same_rate", 0 if current else 1)  # a site change moves no hash
		self.assertEqual(content_hash(build_snapshot(self.map, schema=5)), before)
		self.assertNotIn("settings", build_snapshot(self.map, schema=4))
		api.save_setting_choice({"name": choice, "chosen_value": "Yes", "reason": ""})
		self.assertNotEqual(content_hash(build_snapshot(self.map, schema=5)), before)

	def test_gate_linked_items_show_effect(self):
		row = next(r for r in api.get_settings(self.map)["rows"] if r["setting_key"] == PO_REQUIRED)
		self.assertEqual({g["path"] for g in row["gate_effect"]}, {"Purchase Order not required for Purchase Receipt", "Purchase Order not required for Purchase Invoice"})
		self.assertTrue(all(not g["open"] for g in row["gate_effect"]))  # recommended Yes closes both paths
		api.save_setting_choice({"process_map": self.map, "setting_item": PO_REQUIRED, "chosen_value": "No", "reason": "Counter purchases"})
		row = next(r for r in api.get_settings(self.map)["rows"] if r["setting_key"] == PO_REQUIRED)
		self.assertTrue(all(g["open"] for g in row["gate_effect"]))
		self.assertTrue(row["deviates"])
		self.assertFalse(next(r for r in api.get_settings(self.map)["rows"] if r["setting_key"] == SAME_RATE)["gate_effect"])

	def test_setting_placeholder_reads_choice(self):
		"""Plan 12's {{setting:…}} placeholder resolves to the design's chosen value first."""
		from flowlane.intel.acceptance.library import design_values

		key = "setting:Buying Settings.po_required"
		api.save_setting_choice({"process_map": self.map, "setting_item": PO_REQUIRED, "chosen_value": "No", "reason": "Counter purchases"})
		self.assertEqual(design_values(self.map, ["{{" + key + "}}"])[key], "No")

	def test_document_section_5(self):
		from flowlane.intel.register.document import document_model

		settings.draft_choices(self.map)
		choice = frappe.db.get_value("Intel Setting Choice", {"process_map": self.map, "setting_item": PO_REQUIRED})
		api.save_setting_choice({"name": choice, "chosen_value": "No", "reason": "Counter purchases"})
		client = next(s for s in document_model(self.map, "client")["sections"] if s["no"] == 5)["content"]
		row = next(r for r in client["settings"] if r["setting"] == PO_REQUIRED)
		self.assertTrue(row["deviates"])
		self.assertNotIn("current_value", row)  # AUTO values are builder-only
		builder = next(s for s in document_model(self.map, "builder")["sections"] if s["no"] == 5)["content"]
		self.assertIn("current_value", next(r for r in builder["settings"] if r["setting"] == PO_REQUIRED))
