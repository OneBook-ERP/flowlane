import json

import frappe
from frappe.utils import add_to_date, now_datetime

from flowlane.intel.demo.chains import build_p2p_chain
from flowlane.intel.design.testing import TEST_COMPANY, IntelDesignTestCase
from flowlane.intel.govern import cases, checks
from flowlane.intel.govern.links import mine_links

MR, PO, PR, PI, PE = "Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"
USER = "intel-case-test@example.com"
OTHER = "intel-case-other@example.com"


def conn(a, b, kind="Mapper"):
	return {"from": a, "to": b, "kind": kind, "transition": None, "variant": "Standard", "intel_state": None}


def role_rows():
	out = []
	for dt, lane in ((MR, "Stock"), (PO, "Purchase"), (PR, "Stock"), (PI, "Accounts"), (PE, "Accounts")):
		out += [{"lane": lane, "doctype_name": dt, "action": a, "frappe_roles": "", "users": None} for a in ("Create", "Submit", "Cancel")]
	return out


def snapshot(extra_connections=(), rules=()):
	return {
		"cycle": "P2P",
		"company": TEST_COMPANY,
		"steps": [{"step_id": d, "doctype": d, "lane": "x", "name": d, "intel_state": None} for d in (MR, PO, PR, PI, PE)],
		"connections": [conn(MR, PO), conn(PO, PR), conn(PR, PI), conn(PI, PE, "Payment Reference"), *extra_connections],
		"rules": list(rules),
		"roles": role_rows(),
		"gates": [],
	}


def approval_rule(checkable=1):
	return {
		"rule_type": "Approval",
		"machine_checkable": checkable,
		"rule_field": "grand_total",
		"rule_op": ">",
		"rule_value": "50000",
		"approving_lane": "Purchase",
		"plain_text": "Grand Total > 50000",
		"source": "Workflow",
		"step_id": PO,
	}


class CaseTestCase(IntelDesignTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.map = self.make_design()
		for email in (USER, OTHER):
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}).insert(ignore_permissions=True)
		self.since = add_to_date(now_datetime(), minutes=-1)
		self.addCleanup(frappe.db.rollback)
		self.approval_patch = None

	def make_pack(self, snap=None, effective=None, status="Signed") -> str:
		frappe.flags.intel_pack_write = True
		self.addCleanup(setattr, frappe.flags, "intel_pack_write", None)
		doc = frappe.get_doc(
			{
				"doctype": "Intel Signed Pack",
				"process_map": self.map,
				"cycle": "P2P",
				"company": TEST_COMPANY,
				"version": "1.0",
				"status": status,
				"effective_from": effective or add_to_date(now_datetime(), hours=-1),
				"snapshot": json.dumps(snap or snapshot()),
			}
		).insert(ignore_permissions=True)
		return doc.name

	def chain(self, stages=("mr", "po", "pr", "pi", "pe"), rate=100):
		chain = build_p2p_chain(TEST_COMPANY, start="2026-11-01", stages=stages, rate=rate)
		mine_links(self.since)
		return chain

	def event(self, doctype, name, event, user=USER, lane=None, ts=None, state=None):
		frappe.get_doc(
			{
				"doctype": "Intel Event",
				"ref_doctype": doctype,
				"ref_name": name,
				"company": TEST_COMPANY,
				"event": event,
				"ts": ts or now_datetime(),
				"user": user,
				"lane": lane,
				"ts_quality": "Exact",
				"source": "System",
				"workflow_state": state,
			}
		).insert(ignore_permissions=True)

	def build(self):
		cases.build_cases("P2P", company=TEST_COMPANY)
		return checks.run_checks("P2P", company=TEST_COMPANY)

	def case_of(self, chain):
		return frappe.get_doc("Intel Case", {"cycle": "P2P", "anchor_doctype": PO, "anchor_name": chain["po"]})

	def exceptions(self, type_=None):
		filters = {"company": TEST_COMPANY, **({"exception_type": type_} if type_ else {})}
		return frappe.get_all("Intel Exception", filters=filters, fields=["name", "exception_type", "ref_name", "status", "justification", "transition", "actual"])


class TestCases(CaseTestCase):
	def test_case_per_anchor_with_chain_docs(self):
		chain = self.chain()
		self.make_pack()
		stats = cases.build_cases("P2P", company=TEST_COMPANY)
		self.assertEqual(stats["cases"], 1)
		case = self.case_of(chain)
		self.assertEqual(case.status, "Measured")
		self.assertIn(f"{MR} > {PO} [Mapper]", case.path_signature)
		self.assertIn(f"{PI} > {PE} [Payment Reference]", case.path_signature)
		self.assertNotIn(f"{PO} > {PI}", case.path_signature)  # shadowed by PO > PR > PI

	def test_case_before_first_pack_unmeasured(self):
		chain = self.chain()
		self.make_pack(effective=add_to_date(now_datetime(), days=1))
		stats = self.build()
		self.assertEqual(self.case_of(chain).status, "Unmeasured")
		self.assertEqual(stats["cases"], 0)
		self.assertFalse(self.exceptions())

	def test_pack_in_force_is_latest_effective(self):
		chain = self.chain()
		old = self.make_pack(effective=add_to_date(now_datetime(), days=-3), status="Superseded")
		new = self.make_pack(effective=add_to_date(now_datetime(), hours=-1))
		self.build()
		self.assertEqual(self.case_of(chain).pack, new)
		self.assertNotEqual(old, new)

	def test_rerun_does_not_duplicate_cases(self):
		self.chain()
		self.make_pack()
		cases.build_cases("P2P", company=TEST_COMPANY)
		again = cases.build_cases("P2P", company=TEST_COMPANY)
		self.assertEqual((again["created"], again["updated"]), (0, 1))
