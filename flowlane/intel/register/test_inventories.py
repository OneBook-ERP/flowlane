"""Inventories of sections 9–11 (Plan 13 Task 4): outputs, integrations, data migration."""

import json

import frappe

from flowlane.intel.api import register as api
from flowlane.intel.catalog import onebook
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.register import inventories
from flowlane.intel.register.testing import set_client_codes
from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, lane_hashes, lane_slices

STORY = "As a buyer I want our own PO print so that suppliers see the capex block"


class InventoryTestCase(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		set_client_codes()
		onebook.ensure_onebook_catalog()
		self.map = self.make_design()
		self.po = frappe.db.get_value("Flowlane Map Step", {"process_map": self.map, "step_id": "Purchase Order"})

	def requirement(self, story=STORY) -> str:
		return api.save_requirement({"process_map": self.map, "map_step": self.po, "story": story, "moscow": "Should", "disposition": "Config"})["name"]


class TestOutputs(InventoryTestCase):
	def test_output_inventory_standard_vs_configured(self):
		frappe.get_doc({"doctype": "Print Format", "name": "_Test Intel PO Print", "doc_type": "Purchase Order", "standard": "No", "print_format_type": "Jinja", "html": "<p>{{ doc.name }}</p>", "module": "Buying"}).insert(ignore_permissions=True)
		rows = api.get_outputs(self.map)["rows"]
		standard_report = next(r for r in rows if r["output_type"] == "Report" and r["ref_name"] == "Purchase Order Analysis")
		self.assertEqual((standard_report["standard"], standard_report["origin"], standard_report["ref_doctype"]), (True, "Standard", "Purchase Order"))
		mine = next(r for r in rows if r["output_type"] == "Print Format" and r["ref_name"] == "_Test Intel PO Print")
		self.assertEqual((mine["standard"], mine["origin"], mine["use"]), (False, "Configured", None))
		self.assertTrue({"Report", "Print Format"} <= {r["output_type"] for r in rows})
		made = inventories.draft_outputs(self.map)
		self.assertEqual(made, sum(1 for r in rows if r["standard"] and r["on_site"]))
		self.assertEqual(inventories.draft_outputs(self.map), 0)  # idempotent
		rows = api.get_outputs(self.map)["rows"]
		self.assertEqual(next(r for r in rows if r["ref_name"] == "Purchase Order Analysis")["use"], "Use")
		self.assertIsNone(next(r for r in rows if r["ref_name"] == "_Test Intel PO Print")["use"])  # configured: the consultant decides
		saved = api.save_output({"process_map": self.map, "output_type": "Print Format", "ref_name": "_Test Intel PO Print", "use": "Not used", "standard": 1, "origin": "Standard"})
		self.assertEqual((saved["standard"], saved["origin"]), (0, "Configured"))  # AUTO fields are never the caller's

	def test_new_output_needs_requirement(self):
		with self.assertRaises(frappe.ValidationError):
			api.save_output({"process_map": self.map, "output_type": "Print Format", "ref_name": "PO with capex block", "use": "New"})
		req = self.requirement()
		row = api.save_output({"process_map": self.map, "output_type": "Print Format", "ref_name": "PO with capex block", "use": "New", "requirement": req})
		self.assertEqual((row["standard"], row["requirement"]), (0, req))
		with self.assertRaises(frappe.ValidationError):  # Use needs the output to exist on the site
			api.save_output({"process_map": self.map, "output_type": "Report", "ref_name": "No such report", "use": "Use"})
		with self.assertRaises(frappe.ValidationError):
			api.save_output({"name": row["name"], "use": "Change", "requirement": ""})
		new = next(r for r in api.get_outputs(self.map)["rows"] if r["ref_name"] == "PO with capex block")
		self.assertEqual((new["on_site"], new["use"]), (False, "New"))


class TestIntegrations(InventoryTestCase):
	def test_integration_ids_never_reused(self):
		a = api.save_integration({"process_map": self.map, "direction": "Both", "system": "Supplier portal", "int_id": "MINE-1"})
		b = api.save_integration({"process_map": self.map, "direction": "Inbound", "system": "Bank"})
		self.assertEqual((a["int_id"], b["int_id"]), ("TIC-P2P-I01", "TIC-P2P-I02"))
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Intel Integration", b["name"])
		frappe.flags.intel_register_purge = True
		try:
			frappe.delete_doc("Intel Integration", b["name"], force=True)
		finally:
			frappe.flags.intel_register_purge = None
		c = api.save_integration({"process_map": self.map, "direction": "Outbound", "system": "Tax portal"})
		self.assertEqual(c["int_id"], "TIC-P2P-I03")
		dropped = api.save_integration({"name": a["name"], "status": "Dropped"})
		self.assertEqual((dropped["int_id"], dropped["status"]), ("TIC-P2P-I01", "Dropped"))

	def test_integration_requirement_warning(self):
		req = self.requirement("As a buyer I want POs pushed to the supplier portal so that suppliers confirm")
		row = api.save_integration({"process_map": self.map, "direction": "Both", "system": "Supplier portal", "requirement": req})
		self.assertTrue(row["warnings"])  # no I1 / I2 element yet: a warning, never a block
		api.save_gap_element({"requirement": req, "title": "Portal connector", "fix_type": "I2", "business_reason": "Top suppliers confirm only on the portal"})
		self.assertEqual(api.save_integration({"name": row["name"], "frequency": "Nightly"})["warnings"], [])

	def test_webhook_prefill_host_only(self):
		frappe.get_doc(
			{"doctype": "Webhook", "__newname": "_Test Intel PO hook", "webhook_doctype": "Purchase Order", "webhook_docevent": "on_submit", "request_url": "https://hooks.example.com/po?token=SECRET-TOKEN", "request_method": "POST", "enabled": 0}
		).insert(ignore_permissions=True)
		found = [f for f in api.list_integrations(self.map)["found"] if f["payload"] == "Purchase Order"]
		self.assertEqual(len(found), 1)
		# I2: business words for what is signed; the host is a builder-only hint
		self.assertEqual((found[0]["system"], found[0]["trigger"]), (inventories.WEBHOOK_SYSTEM, "When a Purchase Order is submitted"))
		self.assertEqual((found[0]["host"], found[0]["direction"], found[0]["recorded"]), ("hooks.example.com", "Outbound", False))
		self.assertNotIn("SECRET-TOKEN", frappe.as_json(found))
		row = api.save_integration({"process_map": self.map, **{k: found[0][k] for k in ("direction", "trigger", "payload", "step_code", "source_ref")}, "system": "Supplier portal"})
		self.assertTrue(next(f for f in api.list_integrations(self.map)["found"] if f["payload"] == "Purchase Order")["recorded"])
		name = row["name"] if isinstance(row, dict) else row
		self.assertEqual(frappe.db.get_value(inventories.INTEGRATION, name, "source_host"), "hooks.example.com")  # server-set
		b = build_snapshot(self.map, schema=5, stage="B", base_hash="x")
		self.assertNotIn("hooks.example.com", json.dumps(b))
		self.assertNotIn("on_submit", json.dumps(b["integrations"]))
		from flowlane.intel.register.document import document_model

		self.assertNotIn("hooks.example.com", json.dumps(document_model(self.map, "client")))
		self.assertIn("hooks.example.com", json.dumps(document_model(self.map, "builder")))
		with self.assertRaises(frappe.ValidationError):  # not a webhook of this design
			api.save_integration({"process_map": self.map, "direction": "Outbound", "system": "X", "source_ref": "No such hook"})


class TestMigration(InventoryTestCase):
	def test_migration_template_from_meta(self):
		t = inventories.migration_template("Supplier")
		meta = frappe.get_meta("Supplier")
		cols = t["columns"]
		ranks = [0 if c["reqd"] else 1 if c["fieldtype"] in ("Link", "Dynamic Link") else 2 for c in cols]
		self.assertEqual(ranks, sorted(ranks))  # mandatory, then links, then other data fields
		self.assertEqual(cols[0]["fieldname"], "supplier_name")
		links = [c for c in cols if c["fieldtype"] == "Link"]
		self.assertTrue(links and all(c["options"] for c in links))
		self.assertEqual(next(c for c in cols if c["fieldname"] == "supplier_group")["options"], "Supplier Group")
		for c in cols:
			df = meta.get_field(c["fieldname"])
			self.assertNotIn(df.fieldtype, ("Section Break", "Column Break", "Tab Break", "HTML", "Table", "Table MultiSelect", "Button"))
			self.assertFalse(df.read_only and not df.default, c["fieldname"])
			self.assertFalse(df.is_virtual, c["fieldname"])
			self.assertFalse(df.hidden and not df.reqd, c["fieldname"])
			self.assertEqual(c["label"], df.label or df.fieldname)  # Data Import's header label
		self.assertTrue(set(t["child_tables"]) <= {df.fieldname for df in meta.get_table_fields()})
		self.assertTrue(t["child_tables"])
		for table, child in t["child_tables"].items():
			parent = meta.get_field(table)
			self.assertTrue(all(c["label"].endswith(f"({parent.label})") or c["label"].startswith(f"{table}.") for c in child["columns"]))
		header = inventories.template_csv("Supplier").strip().split(",")
		self.assertEqual(header[:3], [c["label"] for c in cols[:3]])
		self.assertEqual(len(header), len(cols) + sum(len(c["columns"]) for c in t["child_tables"].values()))

	def test_custom_field_in_template_is_configured(self):
		"""A Custom Field the site added appears, tagged Configured. Inserting one in a test would commit (DDL), so this
		reads a user-made field already on the site (the step-card demo's capex fields on Purchase Order)."""
		custom = frappe.get_all("Custom Field", filters={"dt": "Purchase Order", "is_system_generated": 0, "hidden": 0, "read_only": 0, "fieldtype": ["in", ["Check", "Data", "Link"]]}, fields=["fieldname", "label"])
		if not custom:
			self.skipTest("no user-made Custom Field on Purchase Order on this site")
		cols = {c["fieldname"]: c for c in inventories.migration_template("Purchase Order")["columns"]}
		for f in custom:
			self.assertEqual((cols[f.fieldname]["label"], cols[f.fieldname]["origin"]), (f.label, "Configured"))
		self.assertEqual(cols["supplier"]["origin"], "Standard")

	def test_d2_migration_needs_requirement(self):
		made = api.draft_migration(self.map)["created"]
		self.assertEqual(made, 9)
		self.assertEqual(api.draft_migration(self.map)["created"], 0)
		rows = api.list_migration(self.map)["rows"]
		supplier = next(r for r in rows if r["entity"] == "Supplier")
		self.assertEqual(supplier["template"]["columns"][0]["fieldname"], "supplier_name")
		with self.assertRaises(frappe.ValidationError):
			api.save_migration_entity({"name": supplier["name"], "method": "D2"})
		req = self.requirement("As a controller I want supplier balances cleaned on load so that opening balances tie out")
		saved = api.save_migration_entity({"name": supplier["name"], "method": "D2", "requirement": req, "volume": 420, "cleansing_owner": "Accounts team", "cut_off": "2027-03-31"})
		self.assertEqual((saved["method"], saved["volume"]), ("D2", 420))
		with self.assertRaises(frappe.ValidationError):  # one row per entity
			api.save_migration_entity({"process_map": self.map, "entity": "Supplier"})


class TestStageBInventories(InventoryTestCase):
	def test_schema5_stage_b_keys(self):
		req = self.requirement()
		api.save_output({"process_map": self.map, "output_type": "Print Format", "ref_name": "PO with capex block", "use": "New", "requirement": req})
		api.save_integration({"process_map": self.map, "direction": "Both", "system": "Supplier portal", "frequency": "Nightly", "owner_name": "Portal team", "owner_user": "Administrator"})
		api.draft_migration(self.map)
		b5 = build_snapshot(self.map, schema=5, stage="B", base_hash="x")
		self.assertEqual(b5["outputs"], [{"output_type": "Print Format", "ref_name": "PO with capex block", "use": "New", "step_code": None, "req_id": req}])
		self.assertEqual(set(b5["integrations"][0]), {"int_id", "direction", "system", "trigger", "payload", "frequency", "error_handling", "owner_name", "req_id", "status"})
		self.assertEqual(len(b5["migration"]), 9)
		self.assertEqual(set(b5["migration"][0]), {"entity", "source_system", "volume", "cleansing_owner", "cut_off", "checks", "method", "req_id"})
		self.assertNotIn("template_json", json.dumps(b5))
		self.assertNotIn("Administrator", json.dumps(b5["integrations"]))  # the team's owner is not signed
		overall = lane_slices(b5)["Overall"]
		self.assertTrue({"outputs", "integrations", "migration"} <= set(overall))
		b4 = build_snapshot(self.map, schema=4, stage="B", base_hash="x")
		self.assertFalse({"outputs", "integrations", "migration"} & set(b4))
		before = content_hash(b5)
		entity = frappe.db.get_value("Intel Migration Entity", {"process_map": self.map, "entity": "Supplier"})
		api.save_migration_entity({"name": entity, "volume": 420})
		self.assertNotEqual(content_hash(build_snapshot(self.map, schema=5, stage="B", base_hash="x")), before)
		self.assertEqual(content_hash(build_snapshot(self.map, schema=4, stage="B", base_hash="x")), content_hash(b4))
		for p in frappe.get_all("Intel Signed Pack", fields=["name", "snapshot", "content_hash", "lane_hashes"]):
			stored = json.loads(p.snapshot)
			self.assertEqual(content_hash(stored), p.content_hash, p.name)
			if p.lane_hashes:
				self.assertEqual(lane_hashes(stored), json.loads(p.lane_hashes), p.name)

	def test_document_sections_9_to_11(self):
		from flowlane.intel.register.document import document_model

		req = self.requirement()
		api.save_output({"process_map": self.map, "output_type": "Print Format", "ref_name": "PO with capex block", "use": "New", "requirement": req})
		api.save_integration({"process_map": self.map, "direction": "Both", "system": "Supplier portal", "owner_user": "Administrator"})
		api.draft_migration(self.map)
		client = {s["no"]: s for s in document_model(self.map, "client")["sections"]}
		self.assertTrue(all(client[n]["built"] for n in (9, 10, 11)))
		self.assertEqual(client[9]["content"]["groups"][0]["items"][0]["ref_name"], "PO with capex block")
		self.assertEqual(client[10]["content"]["rows"][0]["system"], "Supplier portal")
		self.assertNotIn("owner_user", client[10]["content"]["rows"][0])
		self.assertNotIn("template", client[11]["content"]["rows"][0])
		builder = {s["no"]: s for s in document_model(self.map, "builder")["sections"]}
		self.assertIn("template", builder[11]["content"]["rows"][0])
		self.assertIn("undecided", builder[9]["content"])
		self.assertEqual(client[9]["content"]["groups"][0]["items"][0]["origin"], "New")  # M6

	def test_client_section_9_collapses_standard_kept(self):
		"""M6: the client reads decisions; standard outputs kept as delivered are a count per type."""
		from flowlane.intel.register.document import document_model

		api.draft_outputs(self.map)
		rows = frappe.get_all(inventories.OUTPUT, filters={"process_map": self.map, "standard": 1, "use": "Use"}, pluck="name")
		if not rows:
			self.skipTest("no standard outputs drafted on this site")
		client = {s["no"]: s for s in document_model(self.map, "client")["sections"]}[9]["content"]
		builder = {s["no"]: s for s in document_model(self.map, "builder")["sections"]}[9]["content"]
		self.assertEqual(sum(client["kept_standard"].values()), len(rows))
		listed = [i for g in client["groups"] for i in g["items"]]
		self.assertFalse([i for i in listed if i.get("use") == "Use" and i.get("standard")])
		self.assertEqual(sum(len(g["items"]) for g in builder["groups"]), len(listed) + len(rows))


class TestReadRoles(InventoryTestCase):
	"""M2 / M3: read-only roles get business data only; the CSV template is a builder download for the design's entities."""

	def test_read_roles_business_only(self):
		from unittest import mock

		from flowlane.intel.api import design as design_api

		api.draft_migration(self.map)
		api.save_integration({"process_map": self.map, "direction": "Both", "system": "Supplier portal", "owner_user": "Administrator"})
		with mock.patch.object(design_api, "_has_write", return_value=False):
			rows = api.list_migration(self.map)["rows"]
			ints = api.list_integrations(self.map)["rows"]
		self.assertTrue(rows and all("columns" not in (r.get("template") or {}) for r in rows))
		self.assertTrue(all({"count", "mandatory_count"} == set(r["template"]) for r in rows if r.get("template")))
		self.assertFalse({"owner_user", "source_ref", "source_host"} & set(ints[0]))

	def test_template_download_checks_design(self):
		api.draft_migration(self.map)
		api.download_migration_template(self.map, "Supplier")
		self.assertTrue(frappe.response["filecontent"].startswith("Supplier Name,"))
		with self.assertRaises(frappe.ValidationError):
			api.download_migration_template(self.map, "User")  # not an entity of the plan
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				api.download_migration_template(self.map, "Supplier")
		finally:
			frappe.set_user("Administrator")


APPROVER = "intel-int-approver@example.com"


class TestWebhookRowLifecycle(InventoryTestCase):
	def record(self):
		frappe.get_doc(
			{"doctype": "Webhook", "__newname": "_Test Intel PO hook 2", "webhook_doctype": "Purchase Order", "webhook_docevent": "on_submit", "request_url": "https://hooks.example.com/po", "request_method": "POST", "enabled": 0}
		).insert(ignore_permissions=True)
		found = next(f for f in api.list_integrations(self.map)["found"] if f["payload"] == "Purchase Order")
		row = api.save_integration({"process_map": self.map, **{k: found[k] for k in ("direction", "system", "trigger", "payload", "source_ref")}, "owner_user": "Administrator"})
		return found["source_ref"], row["name"]

	def test_deleted_webhook_never_blocks_the_row(self):
		"""N1: the host is read once, when the row is recorded; the webhook can go later and the row still saves."""
		hook, name = self.record()
		frappe.delete_doc("Webhook", hook, force=True)
		api.save_integration({"name": name, "status": "Dropped"})
		self.assertEqual(frappe.db.get_value(inventories.INTEGRATION, name, ["status", "source_host"]), ("Dropped", "hooks.example.com"))
		doc = frappe.get_doc(inventories.INTEGRATION, name)
		doc.source_host = "evil.example.com"  # a client cannot overwrite the AUTO host
		doc.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value(inventories.INTEGRATION, name, "source_host"), "hooks.example.com")

	def test_builder_fields_permlevel_1(self):
		"""N2: an approver reading through desk / REST gets no host, webhook reference or owner user."""
		from frappe.client import get, get_list

		from flowlane.intel.signoff.test_pack import make_user

		_hook, name = self.record()
		make_user(APPROVER, "Intel Approver")
		frappe.set_user(APPROVER)
		try:
			doc = get(inventories.INTEGRATION, name)
			self.assertEqual({"source_host", "source_ref", "owner_user"} & {k for k, v in doc.items() if v}, set())
			rows = get_list(inventories.INTEGRATION, filters={"name": name}, fields=["name", "system", "source_host", "owner_user", "source_ref"])
			self.assertEqual(len(rows), 1)
			self.assertEqual({k for k, v in rows[0].items() if v} & {"source_host", "source_ref", "owner_user"}, set())
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(get(inventories.INTEGRATION, name)["source_host"], "hooks.example.com")  # builders still read it
