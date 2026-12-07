import json

import frappe

from flowlane.intel.design.testing import TEST_COMPANY, IntelDesignTestCase
from flowlane.intel.register import migrate
from flowlane.intel.register.testing import set_client_codes
from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, lane_hashes, rebuild_args

GOVERNED_CYCLES = ["O2C", "MFG", "INV", "HTP", "EXP"]  # P2P's demo packs predate the frozen approval_state key


def pre_register_gap(map, step, gap_type, title, acceptance="Given … when … then …") -> str:
	"""A gap row as Plans 1–10 left it: no requirement, legacy not yet flagged."""
	doc = frappe.get_doc({"doctype": "Intel Gap", "process_map": map, "map_step": step, "gap_type": gap_type, "title": title, "acceptance_test": acceptance}).insert()
	frappe.db.set_value("Intel Gap", doc.name, "legacy", 0, update_modified=False)
	return doc.name


class TestMigrate(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.map = self.make_design()
		self.po = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Order"})

	def test_migration_keeps_pack_hashes(self):
		packs = frappe.get_all("Intel Signed Pack", fields=["name", "status", "cycle", "process_map", "snapshot", "content_hash", "lane_hashes"])
		pre_register_gap(self.map, self.po, "Custom Field", "Capex flag on the PO")
		pre_register_gap(self.map, None, "Other", "Monthly spend review")
		schema2 = content_hash(build_snapshot(self.map, schema=2))
		schema1 = content_hash(build_snapshot(self.map, schema=1))
		signed = [p for p in packs if p.status == "Signed" and p.cycle in GOVERNED_CYCLES]
		migrate.migrate_gaps()
		self.assertEqual(frappe.db.count("Intel Gap", {"requirement": ["is", "not set"]}), 0)
		for p in packs:
			snap = json.loads(p.snapshot)
			self.assertEqual(content_hash(snap), p.content_hash, p.name)
			self.assertEqual(lane_hashes(snap), json.loads(p.lane_hashes), p.name)
		for p in signed:
			rebuilt = content_hash(build_snapshot(p.process_map, **rebuild_args(json.loads(p.snapshot))))
			self.assertEqual(rebuilt, p.content_hash, p.name)
		self.assertEqual(content_hash(build_snapshot(self.map, schema=2)), schema2)
		self.assertEqual(content_hash(build_snapshot(self.map, schema=1)), schema1)
		# an element added later is not part of a schema-1/2 rebuild
		from flowlane.intel.api import register as api

		req = frappe.get_all("Intel Requirement", filters={"process_map": self.map}, pluck="name", limit=1)[0]
		api.save_gap_element({"requirement": req, "title": "Budget check", "fix_type": "X2"})
		api.save_requirement({"process_map": self.map, "map_step": self.po, "story": "As a buyer I want x so that y", "disposition": "Gap"})
		self.assertEqual(content_hash(build_snapshot(self.map, schema=2)), schema2)

	def test_migration_idempotent_and_ids(self):
		settings = frappe.get_single("Intel Settings")
		settings.set("client_codes", [r for r in settings.client_codes if r.company != TEST_COMPANY])
		settings.save()
		a = pre_register_gap(self.map, self.po, "Workflow", "Two-level PO approval")
		b = pre_register_gap(self.map, self.po, "Report", "Capex report")
		result = migrate.migrate_gaps(self.map)
		self.assertEqual((result["requirements"], result["elements"]), (2, 2))
		self.assertEqual(result["codes_created"], [f"{TEST_COMPANY}: TIC"])
		self.assertEqual(migrate.migrate_gaps(self.map)["requirements"], 0)
		for name, title in ((a, "Two-level PO approval"), (b, "Capex report")):
			g = frappe.db.get_value("Intel Gap", name, ["requirement", "gap_id", "legacy", "approval_status", "map_step"], as_dict=True)
			req = frappe.get_doc("Intel Requirement", g.requirement)
			self.assertRegex(req.req_id, r"^TIC-P2P-R\d{3}$")
			self.assertEqual(g.gap_id, f"{req.req_id}-G1")
			self.assertEqual((g.legacy, g.approval_status), (1, "Proposed"))
			self.assertEqual((req.source, req.moscow, req.disposition, req.story, req.step_code, req.map_step), ("Migrated", "Must", "Gap", title, "P2P.04.01", self.po))
		self.assertEqual(migrate.default_code("Demo Trading Co", "DTC", set()), "DTC")
		self.assertEqual(migrate.default_code("_Test Company", "_TC", set()), "TES1")
		self.assertEqual(migrate.default_code("Acme", "STD", {"ACM1"}), "ACM2")

	def test_legacy_type_to_fix_type(self):
		set_client_codes()
		expected = {"Custom Field": ("C3", "T1"), "Print Format": ("C6", "T1"), "Custom DocType": ("X3", "T3"), "Workflow": ("C4", "T1"), "Report": ("C7", "T1"), "Notification": ("C5", "T1"), "Integration": ("I1", "T1"), "Other": (None, None)}
		names = {t: pre_register_gap(self.map, self.po, t, f"Gap {t}") for t in expected}
		result = migrate.migrate_gaps(self.map)
		for gap_type, (code, tier) in expected.items():
			g = frappe.db.get_value("Intel Gap", names[gap_type], ["fix_type", "tier", "gap_type", "title"], as_dict=True)
			self.assertEqual((g.fix_type, g.tier, g.gap_type, g.title), (code, tier, gap_type, f"Gap {gap_type}"))
		other = frappe.db.get_value("Intel Gap", names["Other"], "gap_id")
		self.assertEqual(result["fix_type_needed"], [other])

	def test_legacy_acceptance_text_kept(self):
		set_client_codes()
		name = pre_register_gap(self.map, self.po, "Print Format", "Capex block on the PO print", "Given a capex PO when printed then the block shows")
		migrate.migrate_gaps(self.map)
		self.assertEqual(frappe.db.get_value("Intel Gap", name, "acceptance_test"), "Given a capex PO when printed then the block shows")
		snap = build_snapshot(self.map, schema=2)
		self.assertIn({"step_id": "Purchase Order", "gap_type": "Print Format", "title": "Capex block on the PO print", "acceptance_test": "Given a capex PO when printed then the block shows"}, snap["gaps"])
		doc = frappe.get_doc("Intel Gap", name)  # editing a legacy element keeps its acceptance text required
		doc.acceptance_test = ""
		self.assertRaises(frappe.ValidationError, doc.save)
