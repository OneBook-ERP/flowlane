import frappe

from flowlane.intel.acceptance import artefacts
from flowlane.intel.acceptance.test_tests import AcceptanceTestCase
from flowlane.intel.api import register as api


def custom_field(fieldname: str, description: str, dt: str = "Purchase Order") -> str:
	"""A Custom Field row without its column (db_insert: no DDL, so the test transaction still rolls back)."""
	doc = frappe.get_doc({"doctype": "Custom Field", "dt": dt, "fieldname": fieldname, "label": fieldname, "fieldtype": "Check", "description": description})
	doc.name = f"{dt}-{fieldname}"
	doc.db_insert()
	return doc.name


class ArtefactTestCase(AcceptanceTestCase):
	def setUp(self):
		super().setUp()
		self.req = self.requirement()
		self.el = self.element(self.req)  # TIC-P2P-R001-G1

	def rows(self):
		return frappe.get_all("Intel Build Artefact", filters={"process_map": self.map}, fields=["gap_id", "ref_doctype", "ref_name", "found_by", "artefact_type"], order_by="ref_name asc")


class TestArtefacts(ArtefactTestCase):
	def test_pure_tags(self):
		text = "Capex flag (TIC-P2P-R001-G1); budget TIC-P2P-R001-G1, DTC-O2C-R014-G12 and x-P2P-R1-G1, TIC-P2P-R01-G1, ACME1-O2C-R1000-G3"
		self.assertEqual(artefacts.pure_tags(text), ["TIC-P2P-R001-G1", "DTC-O2C-R014-G12", "ACME1-O2C-R1000-G3"])
		self.assertEqual(artefacts.pure_tags(None), [])

	def test_scan_links_tagged_custom_field(self):
		self.assertEqual(self.el["gap_id"], "TIC-P2P-R001-G1")
		name = custom_field("custom_tic_flag", "Capex flag — TIC-P2P-R001-G1")
		out = api.scan_artefacts(self.map)
		self.assertEqual(out, {"tagged": 1, "unknown_ids": []})
		self.assertEqual([tuple(r.values()) for r in self.rows()], [("TIC-P2P-R001-G1", "Custom Field", name, "Tag", "Custom Field")])
		self.assertNotIn(("Custom Field", name), {r["ref"] for r in artefacts.uncovered(self.map)})

	def test_manual_link_property_setter(self):
		ps = frappe.get_doc({"doctype": "Property Setter", "doc_type": "Purchase Order", "doctype_or_field": "DocField", "field_name": "tc_name", "property": "reqd", "value": "1", "property_type": "Check"})
		ps.name = "Purchase Order-tc_name-reqd"
		ps.db_insert()
		self.assertIn(("Property Setter", ps.name), {r["ref"] for r in artefacts.uncovered(self.map)})
		api.link_artefact(self.el["gap_id"], "Property Setter", "Property Setter", ps.name, note="Bold supplier")
		self.assertEqual([tuple(r.values()) for r in self.rows()], [("TIC-P2P-R001-G1", "Property Setter", ps.name, "Manual", "Property Setter")])
		self.assertNotIn(("Property Setter", ps.name), {r["ref"] for r in artefacts.uncovered(self.map)})
		self.assertRaises(frappe.ValidationError, api.link_artefact, self.el["gap_id"], "Property Setter", "Property Setter", ps.name)
		self.assertRaises(frappe.ValidationError, api.link_artefact, self.el["gap_id"], "Property Setter", "Property Setter", "No such setter")
		api.link_artefact(self.el["gap_id"], "Commit", commit_ref="abc1234")
		self.assertIn(("TIC-P2P-R001-G1", "Commit", "abc1234", "Manual", "Commit"), [tuple(r.values()) for r in self.rows()])

	def test_unknown_gap_id_reported_not_linked(self):
		custom_field("custom_tic_other", "Belongs to TIC-P2P-R009-G4")
		out = api.scan_artefacts(self.map)
		self.assertEqual(out, {"tagged": 0, "unknown_ids": ["TIC-P2P-R009-G4"]})
		self.assertEqual(self.rows(), [])

	def test_rescan_removes_stale_tag_rows_keeps_manual(self):
		name = custom_field("custom_tic_flag", "TIC-P2P-R001-G1")
		api.scan_artefacts(self.map)
		api.link_artefact(self.el["gap_id"], "Other", "Other", "Supplier briefing note")
		self.assertEqual(len(self.rows()), 2)
		frappe.db.set_value("Custom Field", name, "description", "No tag any more")
		self.assertEqual(api.scan_artefacts(self.map)["tagged"], 0)
		self.assertEqual([(r.ref_name, r.found_by) for r in self.rows()], [("Supplier briefing note", "Manual")])

	def test_code_slice_and_hook_refs(self):
		hook = {"kind": "Hook", "label": "erpnext.x.make → intel_custom_demo.events.make_mr_for_custom", "origin": "Custom", "doctype": "Sales Order", "source": {"note": "hooks.py"}}
		self.assertEqual(artefacts.item_refs(hook)[0], ("Custom App Code", "intel_custom_demo/intel_custom_demo/events.py"))
		if "intel_custom_demo" in frappe.get_installed_apps():
			slices = artefacts._code_slices([hook])
			self.assertEqual(slices[0][0], "intel_custom_demo/intel_custom_demo/events.py")
			self.assertIn("def make_mr_for_custom", slices[0][1])
