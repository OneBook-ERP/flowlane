import json
from unittest import mock

import frappe

from flowlane.intel import nodes
from flowlane.intel.api.stepcard import get_step_card
from flowlane.intel.design.testing import IntelDesignTestCase
from flowlane.intel.signoff.diff import diff_snapshots
from flowlane.intel.signoff.snapshot import SNAPSHOT_SCHEMA, build_snapshot, content_hash, lane_hashes, lane_slices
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
		self.assertEqual(snap["schema"], SNAPSHOT_SCHEMA)  # staged A since Plan 11 (R71); cards unchanged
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

	# ------------------------------------------------------------ fix wave (review I2-I4)

	def test_every_customisation_kind_listed(self):
		frappe.db.savepoint("stepcard_kinds")
		try:
			frappe.get_doc(
				{"doctype": "Notification", "__newname": "Intel SC off", "name": "Intel SC off", "document_type": PO, "event": "Submit",
				 "channel": "System Notification", "enabled": 0, "subject": "x", "recipients": [{"receiver_by_role": "Purchase Manager"}]}
			).insert(ignore_permissions=True)
			for name, values in (
				("Intel SC perm", {"script_type": "Permission Query", "reference_doctype": PO, "script": "conditions = '1=1'"}),
				("Intel SC sched", {"script_type": "Scheduler Event", "event_frequency": "Daily", "script": "frappe.get_all('Purchase Order')"}),
			):
				frappe.get_doc({"doctype": "Server Script", "__newname": name, "name": name, "disabled": 1, **values}).insert(ignore_permissions=True)
			c = card.build_card(PO)
		finally:
			frappe.db.rollback(save_point="stepcard_kinds")
		scripts = {s["name"]: s for s in c["scripts"]["server"]}
		self.assertEqual(scripts["Intel SC perm"]["event"], "Permission Query")
		self.assertEqual(scripts["Intel SC sched"]["event"], "Scheduler Daily")
		self.assertTrue(next(n for n in c["notifications"] if n["name"] == "Intel SC off")["disabled"])
		self.assertIn("Notification | Intel SC off — disabled", {f"{i['kind']} | {i['label']}" for i in c["customisations"]})
		events = {h["event"] for h in c["hooks"]}
		self.assertTrue(any(e.startswith("doc_events[*]:") for e in events))  # every-DocType handlers (Standard, hidden by default)
		if "intel_custom_demo" in frappe.get_installed_apps():
			override = next(h for h in c["hooks"] if h["event"] == "override_whitelisted_methods")
			self.assertEqual(override["origin"], "Custom")
			self.assertIn("intel_custom_demo.overrides.make_purchase_receipt", override["handler"])
			button = next(b for b in c["buttons"] if b["label"] == "Purchase Receipt")
			self.assertEqual(button["overridden_by"]["app"], "intel_custom_demo")
			self.assertEqual(button["origin"], "Standard")  # the button is ERPNext's; the override is the Custom hook (N6)
			self.assertTrue(all(t.get("overridden_by") == "intel_custom_demo" for t in button.get("transitions", []) if t.get("transition")))

	def test_design_hash_stable(self):
		design = self.make_design()
		first = build_snapshot(design)
		self.assertEqual(content_hash(first), content_hash(build_snapshot(design)))
		frappe.db.savepoint("stepcard_up")
		try:
			allow = frappe.db.get_value("User Permission", {}, "allow") or "Company"
			value = frappe.db.get_value(allow, {}, "name")
			frappe.get_doc(
				{"doctype": "User Permission", "user": "Administrator", "allow": allow, "for_value": value, "apply_to_all_doctypes": 1}
			).insert(ignore_permissions=True)
			self.assertEqual(content_hash(first), content_hash(build_snapshot(design)))  # a new user permission is data
		finally:
			frappe.db.rollback(save_point="stepcard_up")

	def test_frozen_card_has_script_lists_and_no_code(self):
		c = card.get_card(PO)
		frozen = card.frozen_card(c)
		self.assertEqual({s["name"] for s in frozen["scripts"]["server"]}, {s["name"] for s in c["scripts"]["server"]})
		self.assertEqual({s["name"] for s in frozen["scripts"]["client"]}, {s["name"] for s in c["scripts"]["client"]})
		self.assertEqual(len(frozen["notes"]), len(c["notes"]))
		for section in card.FROZEN_SECTIONS:
			for item in frozen[section]:
				if (item.get("source") or {}).get("doctype") in card.SCRIPT_SOURCES:
					self.assertNotIn("condition", item)
		keys = set(_walk(frozen))
		self.assertNotIn("users", keys)
		self.assertTrue(all("key" in f for f in frozen["fields"]))

	def test_snapshot_refuses_unreadable_card(self):
		design = self.make_design()
		with mock.patch.object(card, "node_card", side_effect=RuntimeError("boom")):
			with self.assertRaises(card.StepCardError):
				build_snapshot(design)

	def test_missing_node_needs_acknowledgement(self):
		from flowlane.intel.stepcard import jsscan

		design = self.make_design()
		try:
			with mock.patch.object(jsscan, "find_node", return_value=None):
				with self.assertRaises(card.JavaScriptUnread) as raised:
					build_snapshot(design)
				self.assertIn("node not found", str(raised.exception))
				first = build_snapshot(design, js_unread_reason="  node absent on prod;  buttons checked by hand ")
				second = build_snapshot(design, js_unread_reason="node absent on prod; buttons checked by hand")
		finally:
			card.get_card(PO, fresh=True)  # the cache must not keep the card read without node
		self.assertEqual(content_hash(first), content_hash(second))
		# a pack signed with the acknowledgement reproduces from its stored snapshot (the rebuild guards, F3)
		from flowlane.intel.signoff.snapshot import rebuild_args

		args = rebuild_args(json.loads(json.dumps(first)))
		self.assertEqual(args, {"schema": SNAPSHOT_SCHEMA, "stage": "A", "js_unread_reason": "node absent on prod; buttons checked by hand"})
		with mock.patch.object(jsscan, "find_node", return_value=None):
			try:
				self.assertEqual(content_hash(build_snapshot(design, **args)), content_hash(first))
				with self.assertRaises(card.StepCardError):  # F4: at most 500 characters
					build_snapshot(design, js_unread_reason="x" * 501)
			finally:
				card.get_card(PO, fresh=True)
		po_step = next(s["step_id"] for s in first["steps"] if s["doctype"] == PO)
		frozen = first["step_cards"][po_step]
		self.assertEqual(frozen["js_unread_ack"], "node absent on prod; buttons checked by hand")
		self.assertIn("JavaScript not read: parser unavailable (node not found)", frozen["notes"])
		self.assertFalse([b for b in frozen["buttons"] if (b.get("source") or {}).get("doctype") == "Client Script"])

	def test_hidden_condition_change_changes_lane_hash(self):
		design = self.make_design()
		frappe.db.savepoint("stepcard_digest")
		try:
			doc = frappe.get_doc(
				{"doctype": "Notification", "__newname": "Intel SC big PO", "name": "Intel SC big PO", "document_type": PO, "event": "Submit",
				 "channel": "System Notification", "enabled": 1, "subject": "big", "condition": "doc.grand_total > 500000 and doc.status == 'To Receive'",
				 "recipients": [{"receiver_by_role": "Purchase Manager"}]}
			).insert(ignore_permissions=True)
			base = build_snapshot(design)
			lane = next(s["lane"] for s in base["steps"] if s["doctype"] == PO)
			self.assertEqual(lane_hashes(base)[lane], lane_hashes(build_snapshot(design))[lane])
			frozen = json.dumps(base["step_cards"])
			self.assertNotIn("To Receive", frozen)  # masked …
			self.assertIn("condition_digest", frozen)  # … but digested, keyed per site (F2)
			import hashlib

			for item in base["step_cards"][next(s["step_id"] for s in base["steps"] if s["doctype"] == PO)]["notifications"]:
				if item["name"] == "Intel SC big PO":
					self.assertEqual(item["condition_digest"], card.keyed_digest(next(iter([
						"condition=doc.grand_total > 500000 and doc.status == 'To Receive'\nsubject=big"]))))
					self.assertNotEqual(item["condition_digest"], hashlib.sha256(b"condition=doc.grand_total > 500000 and doc.status == 'To Receive'\nsubject=big").hexdigest())
			doc.db_set("condition", "doc.grand_total > 500000 and doc.status == 'Completed'")
			self.assertNotEqual(lane_hashes(base)[lane], lane_hashes(build_snapshot(design))[lane])
		finally:
			frappe.db.rollback(save_point="stepcard_digest")

	def test_frozen_notes_drop_parser_positions(self):
		c = {**card.get_card(PO), "notes": ["client_script:X does not parse: Unexpected token (3:12)"]}
		self.assertEqual(card.frozen_card(c)["notes"], ["client_script:X does not parse: Unexpected token"])

	def test_freeze_builds_fresh(self):
		card.get_card(PO)  # cached now
		with mock.patch.object(card, "build_card", wraps=card.build_card) as build:
			card.get_card(PO)
			self.assertEqual(build.call_count, 0)
			card.get_card(PO, fresh=True)
			self.assertEqual(build.call_count, 1)

	def test_redacted_card(self):
		fake = {
			"rules": [
				{"key": "r1", "condition": "doc.token == 'abc123'", "plain": 'Token is "abc123"', "source": {"doctype": "Server Script", "name": "S"}},
				{"key": "r2", "condition": "self.status == 'Draft'", "source": {"file": "erpnext/x.py"}},
				{"key": "r3", "condition": "self.region == 'North'", "origin": "Custom", "source": {"file": "acme/acme/po.py"}},
			],
			"assignments": [{"key": "a", "users": ["a@x.com", "b@x.com"], "condition": "owner == 'c@x.com'", "source": {"doctype": "Assignment Rule"}}],
			"webhooks": [{"key": "w", "target": "POST hooks.example.com", "source": {"doctype": "Webhook"}}],
			"who": {"workflow": {"transitions": [{"condition": "doc.x == 'y'", "plain": "x == y", "parsed": {"value": "y"}}]}},
		}
		red = card.redact(fake)
		self.assertTrue(red["redacted"])
		self.assertEqual(red["rules"][0]["condition"], 'doc.token == "…"')
		self.assertNotIn("abc123", json.dumps(red))
		self.assertEqual(red["rules"][1]["condition"], "self.status == 'Draft'")  # standard app code is not masked
		self.assertEqual(red["rules"][2]["condition"], 'self.region == "…"')  # custom-app code is (N7)
		self.assertTrue(red["rules"][0]["condition_digest"])
		self.assertNotIn("condition_digest", red["rules"][1])
		self.assertEqual(red["assignments"][0]["condition"], 'owner == "…"')
		self.assertEqual(red["assignments"][0]["user_count"], 2)
		self.assertNotIn("users", red["assignments"][0])
		self.assertNotIn("example.com", json.dumps(red))
		self.assertEqual(red["who"]["workflow"]["transitions"][0]["parsed"]["value"], card.MASK)

	def test_api_membership_and_roles(self):
		from flowlane.intel.signoff.test_pack import make_user

		with self.assertRaises(frappe.PermissionError):
			get_step_card("P2P", "User")  # not a step of the cycle
		approver, reader, consultant = "intel-sc-appr@example.com", "intel-sc-read@example.com", "intel-sc-cons@example.com"
		make_user(approver, "Intel Approver")
		make_user(reader, "Intel Approver")
		frappe.get_doc("User", reader).add_roles("Purchase User")
		make_user(consultant, "Intel Consultant")
		frappe.get_doc("User", consultant).add_roles("Purchase User")
		try:
			frappe.set_user(approver)  # may read the cycle, may not read Purchase Order
			with self.assertRaises(frappe.PermissionError):
				get_step_card("P2P", PO)
			frappe.set_user(reader)
			got = get_step_card("P2P", PO)
			self.assertTrue(got.get("redacted"))
			frappe.set_user(consultant)
			self.assertFalse(get_step_card("P2P", PO).get("redacted"))
		finally:
			frappe.set_user("Administrator")
