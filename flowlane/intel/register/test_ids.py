import json

import frappe

from flowlane.intel.api import design as design_api
from flowlane.intel.design.clone import clone_design
from flowlane.intel.design.testing import TEST_COMPANY, TEST_COMPANY_2, IntelDesignTestCase
from flowlane.intel.register import ids, stepcodes
from flowlane.intel.register.testing import set_client_codes

CYCLES = {c["cycle_name"]: c for c in json.loads((stepcodes.SEED_FILE.parent / "cycles.json").read_text())}
DEAL_STATUSES = ["Qualification", "Demo/Making", "Proposal/Quotation", "Negotiation", "Ready to Close", "Won", "Lost"]


def _codes(rows: list[dict]) -> dict:
	return {r["node"]: r["step_code"] for r in rows}


class TestClientCodes(IntelDesignTestCase):
	def test_client_code_format_and_reserved(self):
		self.addCleanup(frappe.db.rollback)  # also when an assertion fails
		for good in ("TIC", "ACME", "A1", "ABCDEFGH"):
			self.assertEqual(ids.check_code(good), good)
		for bad in ("", "a", "acme", "1AB", "ABCDEFGHI", "AC-ME", "A"):
			self.assertRaises(frappe.ValidationError, ids.check_code, bad)
		self.assertRaises(frappe.ValidationError, ids.check_code, "STD")
		self.assertRaises(frappe.ValidationError, set_client_codes, {TEST_COMPANY: "std"})
		self.assertRaises(frappe.ValidationError, set_client_codes, {TEST_COMPANY: "TIC", TEST_COMPANY_2: "TIC"})
		set_client_codes()
		self.assertEqual(ids.client_code(TEST_COMPANY), "TIC")
		self.assertEqual(ids.client_code(TEST_COMPANY_2), "TIC2")
		set_client_codes({TEST_COMPANY_2: "TICB"})  # no requirement uses TIC2 yet: it may change
		self.assertEqual(ids.client_code(TEST_COMPANY_2), "TICB")
		settings = frappe.get_single("Intel Settings")
		settings.set("client_codes", [r for r in settings.client_codes if r.company != TEST_COMPANY])
		settings.save()
		with self.assertRaisesRegex(frappe.ValidationError, "Set a client code"):
			ids.client_code(TEST_COMPANY)


	def test_client_code_locked_once_used(self):
		set_client_codes()
		map = self.make_design()
		frappe.get_doc({"doctype": "Intel Requirement", "process_map": map, "story": "As a buyer I want x so that y", "moscow": "Must", "disposition": "Fit"}).insert()
		self.assertRaisesRegex(frappe.ValidationError, "cannot be changed", set_client_codes, {TEST_COMPANY: "TICX"})
		settings = frappe.get_single("Intel Settings")
		settings.set("client_codes", [r for r in settings.client_codes if r.company != TEST_COMPANY])
		self.assertRaisesRegex(frappe.ValidationError, "cannot be changed", settings.save)
		set_client_codes({TEST_COMPANY_2: "TICB"})  # unused: free to change


class TestStepCodes(IntelDesignTestCase):
	def _draft(self, cycle, statuses=None, existing=None, members=None):
		return stepcodes.draft_step_codes(cycle, members or stepcodes.cycle_members(CYCLES[cycle]), statuses or {}, existing)

	def test_draft_step_codes_document_order(self):
		p2p = _codes(self._draft("P2P"))
		self.assertEqual(p2p["Material Request"], "P2P.01.01")
		self.assertEqual(p2p["Purchase Order"], "P2P.04.01")
		self.assertEqual(p2p["Sales Order"], "P2P.08.01")
		mfg = _codes(self._draft("MFG"))
		self.assertEqual(mfg["Stock Entry·Material Transfer for Manufacture"], "MFG.06.01")
		self.assertEqual(mfg["Stock Entry·Manufacture"], "MFG.06.02")
		self.assertEqual(mfg["Stock Entry·Material Consumption for Manufacture"], "MFG.06.03")
		self.assertEqual(mfg["Material Request·Purchase"], "MFG.03.02")
		deal = _codes(self._draft("DEAL", {"CRM Deal": DEAL_STATUSES}))
		self.assertEqual(deal["CRM Lead"], "DEAL.01.01")
		self.assertEqual([deal[f"CRM Deal·{s}"] for s in DEAL_STATUSES], [f"DEAL.02.0{i}" for i in range(1, 8)])
		self.assertEqual(deal["Quotation"], "DEAL.03.01")
		# a DocType with a plain row and sub-typed rows: the plain node is .01
		mixed = _codes(stepcodes.draft_step_codes("X", [
			{"member_doctype": "Stock Entry", "discriminator_values": "Manufacture"},
			{"member_doctype": "Stock Entry"},
		], {}))
		self.assertEqual(mixed, {"Stock Entry": "X.01.01", "Stock Entry·Manufacture": "X.01.02"})
		# the committed seed is this draft
		seeded = json.loads(stepcodes.SEED_FILE.read_text())
		self.assertEqual(_codes([r for r in seeded if r["cycle"] == "P2P"]), p2p)

	def test_seed_is_append_only(self):
		first = self._draft("MFG")
		members = [dict(m) for m in stepcodes.cycle_members(CYCLES["MFG"])]
		members = [m for m in members if m["member_doctype"] != "Job Card"]  # removed node
		se = next(m for m in members if m["discriminator_values"] == "Manufacture")
		se["discriminator_values"] = "Manufacture\nRepack"  # new sub-type
		members.append({"member_doctype": "Asset", "discriminator_values": None, "status_flow": 0})  # new DocType
		second = stepcodes.draft_step_codes("MFG", members, {}, first)
		by_node = {r["node"]: r for r in second}
		self.assertEqual(by_node["Job Card"]["retired"], 1)
		self.assertEqual(by_node["Job Card"]["step_code"], "MFG.05.01")
		self.assertEqual(by_node["Stock Entry·Repack"]["step_code"], "MFG.06.05")
		self.assertEqual(by_node["Asset"]["step_code"], "MFG.08.01")
		for row in first:
			self.assertEqual(by_node[row["node"]]["step_code"], row["step_code"])
		# redrafting without the retired node still never hands its number out
		third = stepcodes.draft_step_codes("MFG", members + [{"member_doctype": "Job Card"}], {}, second)
		self.assertEqual({r["node"]: r for r in third}["Job Card"]["step_code"], "MFG.05.01")
		self.assertEqual(len({r["step_code"] for r in third}), len(third))

	def test_step_codes_independent_of_site_data(self):
		self.addCleanup(frappe.db.rollback)  # also when an assertion fails
		self.assertEqual(stepcodes.step_code("DEAL", "CRM Deal·Won"), "DEAL.02.06")
		self.assertEqual(stepcodes.step_code("P2P", "Purchase Order"), "P2P.04.01")
		frappe.get_doc({"doctype": "CRM Deal Status", "deal_status": "_Test Intel Stage", "type": "Ongoing", "position": 3}).insert(ignore_permissions=True)
		self.assertIsNone(stepcodes.step_code("DEAL", "CRM Deal·_Test Intel Stage"))
		code = stepcodes.ensure_step_code("DEAL", "CRM Deal·_Test Intel Stage")
		self.assertEqual(code, "DEAL.02.91")
		self.assertEqual(frappe.db.get_value("Intel Catalog Step", code, "client_specific"), 1)
		self.assertEqual(stepcodes.ensure_step_code("DEAL", "CRM Deal·_Test Intel Stage"), code)  # stable
		self.assertEqual(stepcodes.step_code("DEAL", "CRM Deal·Won"), "DEAL.02.06")  # the seed did not move
		self.assertEqual(stepcodes.ensure_step_code("DEAL", "Intel Custom Doc"), "DEAL.91.91")  # unknown DocType

	def test_design_steps_get_codes(self):
		set_client_codes()
		map = self.make_design()
		steps = frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["step_id", "intel_step_code"])
		codes = {s.step_id: s.intel_step_code for s in steps}
		self.assertTrue(all(codes.values()), codes)
		self.assertEqual(codes["Purchase Order"], "P2P.04.01")
		self.assertEqual(codes.get("START", "P2P.00.00"), "P2P.00.00")
		step = design_api.add_manual_step(map, "Bank upload", "Accounts", "Purchase Invoice")
		self.assertEqual(frappe.db.get_value("Flowlane Map Step", step, "intel_step_code"), "P2P.99.01")
		step2 = design_api.add_manual_step(map, "Courier", "Accounts")
		self.assertEqual(frappe.db.get_value("Flowlane Map Step", step2, "intel_step_code"), "P2P.99.02")
		self.assertEqual(stepcodes.assign_design_codes(map), 0)  # idempotent
		clone = clone_design(map, TEST_COMPANY_2)
		cloned = frappe.get_all("Flowlane Map Step", filters={"process_map": clone}, fields=["step_id", "intel_step_code"])
		self.assertEqual({s.step_id: s.intel_step_code for s in cloned}, {**codes, step_id(step): "P2P.99.01", step_id(step2): "P2P.99.02"})


def step_id(name: str) -> str:
	return frappe.db.get_value("Flowlane Map Step", name, "step_id")
