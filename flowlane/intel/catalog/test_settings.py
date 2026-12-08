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


SHARED = ("Stock Settings", "over_delivery_receipt_allowance")


def stages_blockers(map):
	from flowlane.intel.signoff import stages

	return stages.stage_a_blockers(map)


class TestSharedSettings(IntelDesignTestCase):
	"""I1: a Single settings field has one value for the company, whatever the cycle."""

	def setUp(self):
		from flowlane.intel.design.generate import generate_tobe
		from flowlane.intel.design.testing import TEST_COMPANY, delete_maps

		frappe.set_user("Administrator")
		onebook.ensure_onebook_catalog()
		self.map = self.make_design()
		self.o2c = generate_tobe("O2C", TEST_COMPANY)
		self.addCleanup(lambda: (frappe.db.rollback(), delete_maps([self.o2c]), frappe.db.commit()))
		settings.draft_choices(self.map)
		settings.draft_choices(self.o2c)

	def rows(self, map):
		return {r["setting_key"].split(":", 1)[1]: r for r in settings.inventory(map)}

	def signed(self, map):
		return {r["setting"].split(":", 1)[1]: r for r in build_snapshot(map, schema=5)["settings"]}

	def test_one_choice_shared_by_both_cycles(self):
		key = ".".join(SHARED)
		p2p, o2c = self.rows(self.map), self.rows(self.o2c)
		self.assertEqual(p2p[key]["choice"], o2c[key]["choice"])
		self.assertIn("O2C", p2p[key]["shared_with"])
		company = frappe.db.get_value("Flowlane Process Map", self.map, "intel_company")
		self.assertEqual(frappe.db.count(settings.CHOICE, {"company": company, "settings_doctype": SHARED[0], "fieldname": SHARED[1]}), 1)
		api.save_setting_choice({"name": o2c[key]["choice"], "chosen_value": "5", "reason": "Steel arrives by weight"})  # edited from O2C
		self.assertEqual((self.signed(self.map)[key]["chosen_value"], self.signed(self.o2c)[key]["chosen_value"]), ("5", "5"))
		self.assertIn(f"O2C:{key}", {r["setting"] for r in build_snapshot(self.o2c, schema=5)["settings"]})  # by O2C's own key
		with self.assertRaises(frappe.ValidationError):  # never a second row for the company field
			frappe.get_doc({"doctype": settings.CHOICE, "process_map": self.o2c, "setting_item": f"O2C:{key}", "chosen_value": "0"}).insert(ignore_permissions=True)

	def legacy_row(self, value, reason=None):
		"""A per-design row as Plan 13 Task 2 made them (before choices were shared)."""
		doc = frappe.get_doc({"doctype": settings.CHOICE, "process_map": self.o2c, "setting_item": f"O2C:{'.'.join(SHARED)}", "chosen_value": value, "reason": reason,
			"settings_doctype": SHARED[0], "fieldname": SHARED[1], "company": frappe.db.get_value("Flowlane Process Map", self.o2c, "intel_company"), "recommended_value": "0"})
		doc.name = frappe.generate_hash(length=10)
		doc.creation = doc.modified = frappe.utils.now()
		doc.db_insert()
		return doc.name

	def test_conflict_blocks_stage_a_until_one_is_kept(self):
		from flowlane.intel.signoff import pack as pk
		from flowlane.intel.signoff import stages

		key = ".".join(SHARED)
		p2p_choice = self.rows(self.map)[key]["choice"]
		api.save_setting_choice({"name": p2p_choice, "chosen_value": "5", "reason": "Steel arrives by weight"})
		legacy = self.legacy_row("0")
		self.assertEqual(self.signed(self.o2c)[key]["chosen_value"], "0")  # each design still signs its own row
		self.assertEqual(self.signed(self.map)[key]["chosen_value"], "5")
		self.assertEqual([c["fieldname"] for c in settings.conflicts(self.o2c)], [SHARED[1]])
		self.assertTrue(self.rows(self.o2c)[key]["conflict"])
		self.assertTrue(stages.stage_a_blockers(self.map))
		with self.assertRaises(frappe.ValidationError):
			pk.submit_for_review(self.o2c, [], stage="A")
		api.resolve_setting_conflict(self.o2c, p2p_choice)
		self.assertFalse(frappe.db.exists(settings.CHOICE, legacy))
		self.assertEqual((settings.conflicts(self.o2c), stages.stage_a_blockers(self.o2c)), ([], []))
		self.assertEqual(self.signed(self.o2c)[key]["chosen_value"], "5")

	def test_archived_design_never_blocks(self):
		"""N-m1: a legacy row of an archived design is not a conflict for the live ones; rows name each design's signed A."""
		key = ".".join(SHARED)
		api.save_setting_choice({"name": self.rows(self.map)[key]["choice"], "chosen_value": "5", "reason": "Steel arrives by weight"})
		self.legacy_row("0")
		rows = settings.conflicts(self.map)[0]["rows"]
		self.assertEqual({r["cycle"] for r in rows}, {"P2P", "O2C"})
		self.assertTrue(all("signed_a" in r for r in rows))
		frappe.db.set_value("Flowlane Process Map", self.o2c, "intel_archived", 1, update_modified=False)
		self.assertEqual((settings.conflicts(self.map), stages_blockers(self.map)), ([], []))

	def test_identical_legacy_rows_fold_without_moving_a_hash(self):
		key = ".".join(SHARED)
		self.legacy_row("0")  # agrees with the drafted P2P row
		before = (content_hash(build_snapshot(self.map, schema=5)), content_hash(build_snapshot(self.o2c, schema=5)))
		self.assertEqual(settings.conflicts(self.o2c), [])
		self.assertEqual(settings.merge_identical(frappe.db.get_value("Flowlane Process Map", self.o2c, "intel_company")), 1)
		self.assertEqual((content_hash(build_snapshot(self.map, schema=5)), content_hash(build_snapshot(self.o2c, schema=5))), before)
		self.assertEqual(self.rows(self.map)[key]["choice"], self.rows(self.o2c)[key]["choice"])


class TestDecidedBy(IntelDesignTestCase):
	"""M1: decided_by is server-only and moves only when the chosen value changes."""

	def setUp(self):
		frappe.set_user("Administrator")
		onebook.ensure_onebook_catalog()
		self.map = self.make_design()

	def test_decided_by_server_only(self):
		settings.draft_choices(self.map)
		name = frappe.db.get_value(settings.CHOICE, {"process_map": self.map, "setting_item": SAME_RATE})
		self.assertIsNone(frappe.db.get_value(settings.CHOICE, name, "decided_by"))  # a draft is nobody's decision
		api.save_setting_choice({"name": name, "client_confirmed": 1, "decided_by": "Guest"})
		self.assertIsNone(frappe.db.get_value(settings.CHOICE, name, "decided_by"))  # caller cannot set it
		api.save_setting_choice({"name": name, "chosen_value": "0", "reason": "Rates change at receipt"})
		self.assertEqual(frappe.db.get_value(settings.CHOICE, name, "decided_by"), "Administrator")
		frappe.db.set_value(settings.CHOICE, name, "decided_by", "Guest")
		api.save_setting_choice({"name": name, "reason": "Rates change at receipt for imports"})
		self.assertEqual(frappe.db.get_value(settings.CHOICE, name, "decided_by"), "Guest")  # reason only: unchanged


class TestSharedSeed(IntelDesignTestCase):
	def test_shared_fields_recommend_one_value(self):
		"""N-m4: a field two cycles list is one company choice, so every cycle's seed must recommend the same value."""
		by_field = {}
		for cycle in onebook.seed_catalog()["cycles"]:
			for r in onebook.rows_of(f"settings_{cycle.lower()}.json"):
				by_field.setdefault((r["settings_doctype"], r["fieldname"]), {})[cycle] = str(r.get("recommended_value"))
		shared = {k: v for k, v in by_field.items() if len(v) > 1}
		self.assertTrue(shared)
		self.assertEqual({k: v for k, v in shared.items() if len(set(v.values())) > 1}, {})
