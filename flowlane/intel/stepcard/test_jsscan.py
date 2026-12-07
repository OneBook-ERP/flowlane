import os
import tempfile
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.stepcard import jsscan
from flowlane.intel.stepcard.fields import json_path

PO_LIKE = """
frappe.ui.form.on("Purchase Order", {
	refresh(frm) {
		frm.set_query("project", () => ({ filters: { status: "Open" } }));
		frm.set_query("item_code", "items", () => ({}));
	},
	custom_capex(frm) {
		frm.toggle_reqd(["custom_budget_code", "project"], frm.doc.custom_capex);
		frm.set_df_property("custom_budget_code", "hidden", !frm.doc.custom_capex);
		frm.toggle_display("set_warehouse", frm.doc.is_subcontracted);
		if (!frm.doc.supplier) {
			frappe.throw(__("Pick a supplier first"));
		}
	},
});
frappe.ui.form.on("Purchase Order Item", { qty(frm, cdt, cdn) {} });

erpnext.buying.PurchaseOrderController = class PurchaseOrderController extends erpnext.buying.BuyingController {
	refresh(doc) {
		var me = this;
		if (doc.docstatus == 1) {
			this.frm.add_custom_button(__("Purchase Receipt"), () => {
				me.make_purchase_receipt();
			}, __("Create"));
			this.frm.add_custom_button(__("Invoice"), this.make_purchase_invoice, __("Create"));
			cur_frm.add_custom_button("Plain label", function () { frappe.new_doc("Quality Inspection"); });
		}
	}
	make_purchase_receipt() {
		frappe.model.open_mapped_doc({
			method: "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt",
			frm: this.frm,
		});
	}
	make_purchase_invoice() {
		frappe.model.open_mapped_doc({ method: "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_invoice", frm: cur_frm });
	}
};
"""


class TestJsScan(IntegrationTestCase):
	def _scan(self, code):
		return jsscan.scan_sources([{"key": "k", "code": code}])["k"]

	def test_button_method_resolved_through_method(self):
		result = self._scan(PO_LIKE)
		buttons = {b["label"]: b for b in result["buttons"]}
		receipt = buttons["Purchase Receipt"]
		self.assertEqual(receipt["group"], "Create")
		self.assertEqual(receipt["condition"], "doc.docstatus == 1")
		method = "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt"
		self.assertEqual(receipt["targets"], [{"kind": "open_mapped_doc", "method": method}])
		self.assertEqual(buttons["Invoice"]["targets"][0]["method"].rsplit(".", 1)[1], "make_purchase_invoice")
		items = [{"key": "b", "label": "Purchase Receipt", "targets": receipt["targets"]}]
		jsscan._link_transitions(items, "Purchase Order")
		if frappe.db.exists("Intel Transition", {"method": method, "active": 1}):
			link = items[0]["transitions"][0]
			self.assertEqual((link["from"], link["to"], link["kind"], link["direction"]), ("Purchase Order", "Purchase Receipt", "Mapper", "out"))

	def test_button_literal_label_and_group(self):
		buttons = {b["label"]: b for b in self._scan(PO_LIKE)["buttons"]}
		plain = buttons["Plain label"]
		self.assertIsNone(plain.get("group"))
		self.assertEqual(plain["targets"], [{"kind": "new_doc", "doctype": "Quality Inspection"}])
		items = [{"label": "Plain label", "targets": plain["targets"]}]
		jsscan._link_transitions(items, "Purchase Order")
		self.assertEqual(items[0]["transitions"], [{"to": "Quality Inspection", "kind": "new_doc", "direction": "out"}])

	def test_dynamic_field_rules(self):
		dynamic = self._scan(PO_LIKE)["dynamic"]
		got = {(d["action"], tuple(d["fields"]), d.get("table"), d.get("property"), d.get("handler")) for d in dynamic}
		self.assertIn(("set_query", ("project",), None, None, "refresh"), got)
		self.assertIn(("set_query", ("item_code",), "items", None, "refresh"), got)
		self.assertIn(("toggle_reqd", ("custom_budget_code", "project"), None, None, "custom_capex"), got)
		self.assertIn(("set_df_property", ("custom_budget_code",), None, "hidden", "custom_capex"), got)
		self.assertIn(("toggle_display", ("set_warehouse",), None, None, "custom_capex"), got)

	def test_form_handlers_listed(self):
		result = self._scan(PO_LIKE)
		handlers = {h["doctype"]: h["events"] for h in result["handlers"]}
		self.assertEqual(handlers["Purchase Order"], ["refresh", "custom_capex"])
		self.assertEqual(handlers["Purchase Order Item"], ["qty"])
		throw = result["throws"][0]
		self.assertEqual((throw["message"], throw["condition"], throw["handler"]), ("Pick a supplier first", "!frm.doc.supplier", "custom_capex"))

	def test_syntax_error_isolated(self):
		results = jsscan.scan_sources(
			[{"key": "bad", "code": "frappe.ui.form.on('X', { refresh(frm) {"}, {"key": "good", "code": PO_LIKE}]
		)
		self.assertFalse(results["bad"]["ok"])
		self.assertTrue(results["bad"]["error"])
		self.assertTrue(results["good"]["ok"])
		self.assertTrue(results["good"]["buttons"])

	def test_js_never_executed(self):
		marker = os.path.join(tempfile.mkdtemp(), "ran.txt")
		code = f"require('fs').writeFileSync({marker!r}, 'x');\nfrappe.ui.form.on('Purchase Order', {{ refresh(frm) {{}} }});"
		result = self._scan(code)
		self.assertTrue(result["ok"])
		self.assertFalse(os.path.exists(marker))

	def test_parser_unavailable_note(self):
		with mock.patch.object(jsscan, "find_acorn", return_value=None):
			items = jsscan.js_items("Purchase Order", json_path("Purchase Order"))
		self.assertEqual(items["buttons"], [])
		self.assertTrue(any("parser unavailable" in n for n in items["notes"]))

	def test_node_found_in_nvm_and_settings(self):
		home = tempfile.mkdtemp()
		paths = {}
		for version in ("v9.11.2", "v24.13.0", "v18.20.1"):
			path = os.path.join(home, ".nvm", "versions", "node", version, "bin", "node")
			os.makedirs(os.path.dirname(path))
			with open(path, "w") as f:
				f.write("#!/bin/sh\n")
			os.chmod(path, 0o755)
			paths[version] = path
		with mock.patch.dict(os.environ, {"NVM_DIR": ""}):
			found = jsscan.nvm_nodes(home)
		self.assertEqual(found, [paths["v24.13.0"], paths["v18.20.1"], paths["v9.11.2"]])  # newest first, by number not text
		# a supervisor/systemd worker: no node on PATH or in /usr/bin, nvm only under the bench user's home
		with (
			mock.patch.object(jsscan.shutil, "which", return_value=None),
			mock.patch.object(jsscan, "NODE_FALLBACKS", ()),
			mock.patch.object(jsscan, "_setting", return_value=None),
			mock.patch.dict(os.environ, {"NVM_DIR": os.path.join(home, ".nvm")}),
			mock.patch.object(os.path, "expanduser", return_value=home),
		):
			self.assertEqual(jsscan.find_node(), paths["v24.13.0"])
			with mock.patch.object(jsscan, "_setting", return_value=paths["v18.20.1"]):
				self.assertEqual(jsscan.find_node(), paths["v18.20.1"])  # Intel Settings › Node Path wins

	def test_purchase_order_buttons_link_transitions(self):
		items = jsscan.js_items("Purchase Order", json_path("Purchase Order"))
		receipt = next(b for b in items["buttons"] if b["label"] == "Purchase Receipt")
		self.assertEqual(receipt["group"], "Create")
		self.assertEqual(receipt["origin"], "Standard")
		self.assertTrue(receipt["source"]["file"].endswith("purchase_order/purchase_order.js"))
		out = [t for t in receipt.get("transitions", []) if t["direction"] == "out"]
		self.assertEqual({(t["to"], t["kind"]) for t in out}, {("Purchase Receipt", "Mapper")})
		incoming = next(b for b in items["buttons"] if b["label"] == "Material Request")
		self.assertEqual({t["direction"] for t in incoming.get("transitions", [])}, {"in"})
