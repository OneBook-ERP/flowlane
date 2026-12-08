"""Signed Process Pack workflow: submit for review, per-scope approval, withdraw, versions with lane carry-forward."""

import json

import frappe
from frappe import scrub
from frappe.utils import now_datetime
from frappe.utils.synchronization import filelock

from flowlane.flowlane_intel.doctype.intel_signed_pack.intel_signed_pack import FLAG
from flowlane.intel.signoff.diff import diff_snapshots
from flowlane.intel.signoff import stages
from flowlane.intel.signoff.snapshot import OVERALL, SINCE_SCHEMA, UNTIL_SCHEMA, build_snapshot, content_hash, lane_hashes, shape_row
from flowlane.intel.signoff.svg import sanitize_svg

PACK = "Intel Signed Pack"
CONSULTANT_ROLES = ("Intel Consultant", "System Manager")
APPROVER_ROLE = "Intel Approver"
# A pack's stage group is the set it versions and supersedes with; governance reads GOVERNED_STAGES only (R72).
GOVERNED_STAGES = stages.GOVERNED_STAGES


def stage_group(stage: str | None) -> tuple[str, ...]:
	return ("B",) if stage == "B" else GOVERNED_STAGES


def _require_consultant() -> None:
	if not set(frappe.get_roles()) & set(CONSULTANT_ROLES):
		frappe.throw(frappe._("Only an Intel Consultant can do this"), frappe.PermissionError)


def submit_for_review(map: str, signatories: list[dict], diagram_svg: str = "", js_unread_reason: str = "", stage: str = "A") -> str:
	"""`js_unread_reason`: the consultant's acknowledgement when a step's JavaScript cannot be read on this bench; it is
	frozen into that step's card (R59c). Without it such a submit is refused with the reason. `stage` B needs the
	current signed A and no blockers (R73); it is versioned in its own group and never governed."""
	_require_consultant()
	if stage not in ("A", "B"):
		frappe.throw(frappe._("Stage must be A or B"))
	js_unread_reason = " ".join((js_unread_reason or "").split())
	if len(js_unread_reason) > 500:
		frappe.throw(frappe._("The reason for submitting without JavaScript may be at most 500 characters"))
	diagram_svg = sanitize_svg(diagram_svg)
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_role", "intel_cycle", "intel_company"], as_dict=True)
	if not m or not m.intel_role:
		frappe.throw(frappe._("{0} is not a Process Intel design").format(map))
	base_pack = None
	if stage == "B":
		base_pack = stages.current_a_pack(map)
		blockers = stages.stage_b_blockers(map, base_pack)
		if blockers:
			frappe.throw("<br>".join(blockers), title=frappe._("Stage B cannot be submitted"))
		snap = build_snapshot(map, stage="B", base_hash=frappe.db.get_value(PACK, base_pack, "content_hash"))
	else:
		blockers = stages.stage_a_blockers(map)
		if blockers:
			frappe.throw("<br>".join(blockers), title=frappe._("Stage A cannot be submitted"))
		snap = build_snapshot(map, js_unread_reason=js_unread_reason)
		if not snap["steps"]:
			frappe.throw(frappe._("The design has no steps; add steps before submitting for review"))
	hashes = lane_hashes(snap)
	previous = _previous_signed(m.intel_cycle, m.intel_company, stage)
	prev_snap = json.loads(previous.snapshot) if previous else None
	prev_hashes = json.loads(previous.lane_hashes) if previous else {}
	rows = _signatory_rows(signatories, hashes, previous, prev_hashes)
	change_summary = diff_snapshots(prev_snap, snap)
	upgrade = bool(prev_snap) and prev_snap.get("schema", 1) < snap.get("schema", 1)
	if upgrade:
		# every lane re-signs once because new keys join the lanes (R59, R71): say so, and version by the lanes alone (M1)
		change_summary["schema_upgrade"] = True
	pack = frappe.get_doc(
		{
			"doctype": PACK,
			"process_map": map,
			"cycle": m.intel_cycle,
			"company": m.intel_company,
			"stage": stage,
			"base_pack": base_pack,
			"app_versions": json.dumps(app_versions(), sort_keys=True),
			"version": _next_version(previous, lane_hashes(_project(snap, prev_snap)) if upgrade else hashes, prev_hashes),
			"status": "In Review",
			"snapshot": json.dumps(snap, sort_keys=True, separators=(",", ":")),
			"content_hash": content_hash(snap),
			"lane_hashes": json.dumps(hashes, sort_keys=True),
			"previous_pack": previous.name if previous else None,
			"change_summary": json.dumps(change_summary, sort_keys=True),
			"diagram_svg": diagram_svg,
			"submitted_by": frappe.session.user,
			"submitted_on": now_datetime(),
			"signatories": rows,
		}
	)
	with filelock(f"intel_pack_{scrub(m.intel_cycle)}_{scrub(m.intel_company)}"):
		if frappe.db.exists(PACK, {"cycle": m.intel_cycle, "company": m.intel_company, "status": "In Review", "stage": ["in", stage_group(stage)]}):
			frappe.throw(frappe._("A pack for this design is already In Review; withdraw it first"))
		with _pack_write():
			pack.insert(ignore_permissions=True)
	return pack.name


def app_versions() -> dict:
	"""{app: version} of the installed apps at submit: frozen on the pack, never hashed (R77)."""
	out = {}
	for app in frappe.get_installed_apps():
		try:
			out[app] = str(frappe.get_attr(f"{app}.__version__"))
		except Exception:
			out[app] = None
	return out


def _previous_signed(cycle: str, company: str, stage: str = "A"):
	"""The version a new pack follows: the group's Signed pack; for B also a B a newer A superseded (I1), so B
	versions keep counting."""
	name = frappe.db.get_value(
		PACK,
		{"cycle": cycle, "company": company, "status": ["in", ["Signed", "Superseded"] if stage == "B" else ["Signed"]], "stage": ["in", stage_group(stage)]},
		"name",
		order_by="effective_from desc, creation desc",
	)
	return frappe.get_doc(PACK, name) if name else None


def _project(snap: dict, prev_snap: dict) -> dict:
	"""The new snapshot seen at the previous pack's schema, for versioning across a schema upgrade: keys the old schema
	did not have are dropped, step codes stripped, and the gaps stage A no longer carries taken from the old pack."""
	schema = prev_snap.get("schema", 1)
	out = {k: v for k, v in snap.items() if SINCE_SCHEMA.get(k, 1) <= schema}
	if "steps" in out:
		out["steps"] = [shape_row("steps", s, schema) for s in out["steps"]]
	if "gaps" in prev_snap and "gaps" not in out and UNTIL_SCHEMA.get("gaps", 99) >= schema:
		out["gaps"] = prev_snap["gaps"]
	return out


def _next_version(previous, hashes: dict, prev_hashes: dict) -> str:
	if not previous:
		return "1.0"
	try:
		major, minor = (int(p) for p in (previous.version or "").split("."))
	except ValueError:
		return "1.0"
	lanes = [lane for lane in hashes if lane != OVERALL]
	changed = [lane for lane in lanes if prev_hashes.get(lane) != hashes[lane]]
	if lanes and len(changed) * 2 > len(lanes):
		return f"{major + 1}.0"
	return f"{major}.{minor + 1}"


def _signatory_rows(signatories: list[dict], hashes: dict, previous, prev_hashes: dict) -> list[dict]:
	by_scope = _check_signatories(signatories, set(hashes))
	prev_rows = {r.scope: r for r in previous.signatories} if previous else {}
	rows = []
	for scope in hashes:
		s = by_scope[scope]
		row = {"scope": scope, "user": s["user"], "designation": s.get("designation"), "status": "Pending"}
		carried = prev_rows.get(scope)
		if scope != OVERALL and carried and prev_hashes.get(scope) == hashes[scope] and carried.status in ("Approved", "Carried"):
			row.update(status="Carried", carried_from=previous.name, approved_hash=carried.approved_hash, acted_on=now_datetime())
		rows.append(row)
	return rows


def _check_signatories(signatories: list[dict], scopes: set) -> dict:
	by_scope = {}
	for s in signatories or []:
		if s["scope"] in by_scope:
			frappe.throw(frappe._("Scope {0} has more than one signatory").format(s["scope"]))
		by_scope[s["scope"]] = s
	missing, extra = scopes - set(by_scope), set(by_scope) - scopes
	if missing or extra:
		frappe.throw(
			frappe._("Signatories must cover each lane and Overall exactly once. Missing: {0}. Unknown: {1}").format(
				", ".join(sorted(missing)) or "-", ", ".join(sorted(extra)) or "-"
			)
		)
	for s in by_scope.values():
		_check_approver(s["user"])
	return by_scope


def _check_approver(user: str) -> None:
	enabled_desk = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
	if not enabled_desk or not enabled_desk.enabled or enabled_desk.user_type != "System User":
		frappe.throw(frappe._("{0} is not an enabled Desk user").format(user))
	if APPROVER_ROLE not in frappe.get_roles(user):
		frappe.throw(frappe._("{0} does not have the Intel Approver role").format(user))


def act(pack: str, scope: str, decision: str, comment: str = "") -> dict:
	if decision not in ("Approve", "Reject"):
		frappe.throw(frappe._("Decision must be Approve or Reject"))
	if APPROVER_ROLE not in frappe.get_roles():
		frappe.throw(frappe._("Only an Intel Approver can sign"), frappe.PermissionError)
	frappe.db.get_value(PACK, pack, "name", for_update=True)
	doc = frappe.get_doc(PACK, pack)
	if doc.status != "In Review":
		frappe.throw(frappe._("Only a pack In Review can be signed"))
	if doc.stage == "B" and doc.base_pack != stages.current_a_pack(doc.process_map):
		frappe.throw(
			frappe._("Stage A changed or was signed again since this stage-B pack was submitted: withdraw it and submit B on the current A")
		)
	row = next((r for r in doc.signatories if r.scope == scope and r.user == frappe.session.user), None)
	if not row:
		frappe.throw(frappe._("You are not the signatory for {0}").format(scope), frappe.PermissionError)
	if row.status != "Pending":
		frappe.throw(frappe._("{0} is already {1}").format(scope, row.status))
	if content_hash(json.loads(doc.snapshot)) != doc.content_hash:
		frappe.throw(frappe._("The pack content no longer matches its hash; approvals are invalid"))
	row.status = "Approved" if decision == "Approve" else "Rejected"
	row.approved_hash = doc.content_hash if decision == "Approve" else None
	row.acted_on, row.comment = now_datetime(), comment
	if _fully_signed(doc):
		_sign(doc)
	with _pack_write():
		doc.save(ignore_permissions=True)
	return {"status": doc.status, "scope": scope, "decision": row.status}


def _fully_signed(doc) -> bool:
	return all(
		r.status == "Carried" or (r.status == "Approved" and r.approved_hash == doc.content_hash) for r in doc.signatories
	)


def _sign(doc) -> None:
	doc.status, doc.effective_from = "Signed", now_datetime()
	older = frappe.get_all(
		PACK,
		filters={"cycle": doc.cycle, "company": doc.company, "status": "Signed", "name": ["!=", doc.name], "stage": ["in", stage_group(doc.stage)]},
		pluck="name",
	)
	for name in older:
		frappe.db.set_value(PACK, name, "status", "Superseded")
	if doc.stage != "B":
		_retire_stale_b(doc)


def _retire_stale_b(doc) -> None:
	"""A new A (or Full) takes the stage-B packs signed or in review on an older A with it (I1, R73): an open B is
	withdrawn, a signed B superseded, so no B on a flow that is no longer in force reads as current."""
	stale = frappe.get_all(
		PACK,
		filters={"cycle": doc.cycle, "company": doc.company, "stage": "B", "status": ["in", ["In Review", "Signed"]], "base_pack": ["!=", doc.name]},
		fields=["name", "status"],
	)
	for b in stale:
		frappe.db.set_value(PACK, b.name, "status", "Withdrawn" if b.status == "In Review" else "Superseded")


def withdraw(pack: str) -> None:
	_require_consultant()
	doc = frappe.get_doc(PACK, pack)
	if doc.status != "In Review":
		frappe.throw(frappe._("Only a pack In Review can be withdrawn"))
	doc.status = "Withdrawn"
	with _pack_write():
		doc.save(ignore_permissions=True)


class _pack_write:
	"""Context: workflow code may touch frozen pack fields."""

	def __enter__(self):
		self.prev = frappe.flags.get(FLAG)
		frappe.flags[FLAG] = True

	def __exit__(self, *exc):
		frappe.flags[FLAG] = self.prev
