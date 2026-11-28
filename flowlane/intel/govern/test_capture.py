from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.govern import capture


class TestCapture(IntegrationTestCase):
	def setUp(self):
		frappe.db.set_single_value("Intel Settings", "enable_event_capture", 0)
		capture.clear_cache()
		p = patch.object(capture, "cycle_members", return_value={"ToDo"})
		p.start()
		self.addCleanup(p.stop)
		self.addCleanup(capture.clear_cache)

	def _on(self):
		frappe.db.set_single_value("Intel Settings", "enable_event_capture", 1)
		capture.clear_cache()

	def _todo(self):
		return frappe.get_doc({"doctype": "ToDo", "description": "intel capture test"}).insert()

	def _events(self, todo):
		return frappe.get_all("Intel Event", filters={"ref_doctype": "ToDo", "ref_name": todo.name}, pluck="event")

	def test_capture_off_writes_nothing(self):
		todo = self._todo()
		capture.on_submit(todo, "on_submit")
		self.assertEqual(self._events(todo), [])

	def test_capture_on_writes_created_and_submitted(self):
		self._on()
		todo = self._todo()
		capture.on_submit(todo, "on_submit")
		self.assertEqual(sorted(self._events(todo)), ["Created", "Submitted"])

	def test_capture_error_never_blocks_save(self):
		self._on()
		log = patch.object(capture, "_safe_log")  # the failure is logged, but not into the site's Error Log
		logged = log.start()
		self.addCleanup(log.stop)
		with patch.object(capture, "_lane_for", side_effect=RuntimeError("boom")):
			todo = self._todo()  # save succeeds although the event write raises
		logged.assert_called()
		self.assertTrue(frappe.db.exists("ToDo", todo.name))
		self.assertEqual(self._events(todo), [])
		# whole-hook path: failing member lookup is also swallowed
		with patch.object(capture, "cycle_members", side_effect=RuntimeError("boom")):
			self._todo()

	def test_workflow_state_change_event(self):
		self._on()
		todo = self._todo()
		before = frappe.copy_doc(todo)
		before.workflow_state = "Draft"
		todo.workflow_state = "Approved"
		with patch.object(type(todo), "get_doc_before_save", return_value=before):
			capture.on_update(todo, "on_update")
		rows = frappe.get_all("Intel Event", filters={"ref_name": todo.name, "event": "State Changed"}, fields=["workflow_state"])
		self.assertEqual([r.workflow_state for r in rows], ["Approved"])

	def test_own_doctypes_skipped(self):
		self._on()
		with patch.object(capture, "cycle_members", return_value={"Intel Event"}):
			ev = frappe.get_doc({"doctype": "Intel Event", "ref_doctype": "User", "ref_name": "Administrator",
				"event": "Manual", "ts": "2026-01-01 10:00:00", "source": "Manual"}).insert()
		self.assertEqual(frappe.db.count("Intel Event", {"ref_doctype": "Intel Event", "ref_name": ev.name}), 0)

	def test_after_submit_state_change(self):
		self._on()
		todo = self._todo()
		before = frappe.copy_doc(todo)
		before.workflow_state = "Pending"
		todo.workflow_state = "Approved"
		with patch.object(type(todo), "get_doc_before_save", return_value=before):
			capture.on_update(todo, "on_update_after_submit")
		self.assertEqual(frappe.db.count("Intel Event", {"ref_name": todo.name, "event": "State Changed"}), 1)
		import flowlane.hooks as h
		self.assertEqual(h.doc_events["*"]["on_update_after_submit"], "flowlane.intel.govern.capture.on_update")

	def test_non_member_writes_nothing(self):
		self._on()
		with patch.object(capture, "cycle_members", return_value={"Note"}):
			todo = self._todo()
		self.assertEqual(self._events(todo), [])

	def test_reentrancy_guard(self):
		self._on()
		seen = []

		def boom_log(*a, **k):
			seen.append(1)
			capture.on_after_insert(frappe.get_doc({"doctype": "ToDo", "description": "r"}), None)  # re-enter

		with patch.object(capture, "_lane_for", side_effect=RuntimeError("x")), patch("frappe.log_error", boom_log):
			self._todo()
		self.assertEqual(len(seen), 1)
