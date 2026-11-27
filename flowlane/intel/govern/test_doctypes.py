import frappe
from frappe.tests import IntegrationTestCase


class TestGovernDoctypes(IntegrationTestCase):
	def _event(self, **kw):
		d = {"doctype": "Intel Event", "ref_doctype": "User", "ref_name": "Administrator", "event": "Created",
			"ts": "2026-01-01 10:00:00", "source": "Import"}
		d.update(kw)
		return frappe.get_doc(d).insert()

	def test_event_dedupe_key(self):
		first = self._event()
		self.assertTrue(first.fingerprint)
		with self.assertRaises(frappe.UniqueValidationError):
			self._event()
		self._event(source="Manual")
		self._event(ts="2026-01-01 10:00:01")

	def test_exception_fingerprint_unique(self):
		def exc(**kw):
			d = {"doctype": "Intel Exception", "exception_type": "Role", "ref_doctype": "User", "ref_name": "Administrator", "expected": "Buying"}
			d.update(kw)
			return frappe.get_doc(d).insert()

		a = exc()
		self.assertEqual(len(a.fingerprint), 40)
		with self.assertRaises(frappe.UniqueValidationError):
			exc(justification="different text must not change the key")
		exc(exception_type="Approval")

	def test_doc_link_and_case_unique(self):
		link = {"doctype": "Intel Doc Link", "from_doctype": "User", "from_name": "a", "to_doctype": "User", "to_name": "b"}
		frappe.get_doc(link).insert()
		with self.assertRaises(frappe.UniqueValidationError):
			frappe.get_doc({**link, "transition": "t"}).insert()
		case = {"doctype": "Intel Case", "cycle": "P2P", "anchor_doctype": "User", "anchor_name": "a"}
		frappe.get_doc(case).insert()
		with self.assertRaises(frappe.UniqueValidationError):
			frappe.get_doc(case).insert()
