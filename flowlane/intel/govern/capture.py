"""Event capture hook. Cheap when off; never raises into a user's save."""

import frappe

_FLAG_KEY = "flowlane_intel_capture_enabled"
_MEMBERS_KEY = "flowlane_intel_cycle_members"
_OWN_PREFIXES = ("Intel ", "Flowlane ")
_SAVEPOINT = "intel_capture"


def capture_enabled() -> bool:
	val = frappe.cache.get_value(_FLAG_KEY)
	if val is None:
		try:
			val = 1 if frappe.db.get_single_value("Intel Settings", "enable_event_capture") else 0
		except Exception:
			val = 0  # pre-migrate: table missing, treat as off
		frappe.cache.set_value(_FLAG_KEY, val)
	return bool(val)


def cycle_members() -> set:
	local = getattr(frappe.local, "intel_cycle_members", None)
	if local is not None:
		return local
	val = frappe.cache.get_value(_MEMBERS_KEY)
	if val is None:
		val = sorted(set(frappe.get_all("Intel Cycle Member", pluck="member_doctype")))
		frappe.cache.set_value(_MEMBERS_KEY, val)
	frappe.local.intel_cycle_members = set(val)
	return frappe.local.intel_cycle_members


def clear_cache(doc=None, method=None):
	frappe.cache.delete_value(_FLAG_KEY)
	frappe.cache.delete_value(_MEMBERS_KEY)
	frappe.local.intel_cycle_members = None


def _should_capture(doc) -> bool:
	if not capture_enabled():
		return False
	if doc.doctype.startswith(_OWN_PREFIXES):
		return False
	return doc.doctype in cycle_members()


def _lane_for(user, company):
	if not user:
		return None
	for co in ([company, ""] if company else [""]):
		lane = frappe.db.get_value("Intel User Lane", {"user": user, "company": co or ["is", "not set"]}, "lane")
		if lane:
			return lane
	return None


def record(doc, event, workflow_state=None):
	frappe.db.savepoint(_SAVEPOINT)  # a failed insert must not leave the user's own save half-done
	try:
		company = doc.get("company")
		frappe.get_doc(
			{
				"doctype": "Intel Event",
				"ref_doctype": doc.doctype,
				"ref_name": doc.name,
				"company": company,
				"event": event,
				"ts": frappe.utils.now_datetime(),
				"user": frappe.session.user,
				"lane": _lane_for(frappe.session.user, company),
				"ts_quality": "Exact",
				"source": "System",
				"workflow_state": workflow_state or doc.get("workflow_state"),
			}
		).insert(ignore_permissions=True)
	except frappe.UniqueValidationError:
		frappe.db.rollback(save_point=_SAVEPOINT)  # already recorded
	except Exception:
		frappe.db.rollback(save_point=_SAVEPOINT)
		_safe_log()


def _safe_log():
	try:
		frappe.log_error(title="Intel capture failed")
	except Exception:
		pass


def _guarded(doc, fn):
	# Re-entrancy guard: log_error inserts an Error Log, which would re-enter this hook.
	if getattr(frappe.local, "intel_capture_busy", False):
		return
	frappe.local.intel_capture_busy = True
	try:
		if _should_capture(doc):
			fn()
	except Exception:
		_safe_log()
	finally:
		frappe.local.intel_capture_busy = False


def on_after_insert(doc, method=None):
	_guarded(doc, lambda: record(doc, "Amended" if doc.get("amended_from") else "Created"))


def on_submit(doc, method=None):
	_guarded(doc, lambda: record(doc, "Submitted"))


def on_cancel(doc, method=None):
	_guarded(doc, lambda: record(doc, "Cancelled"))


def on_update(doc, method=None):
	def _state_changed():
		before = doc.get_doc_before_save()
		if before is not None and before.get("workflow_state") != doc.get("workflow_state"):
			record(doc, "State Changed")

	_guarded(doc, _state_changed)
