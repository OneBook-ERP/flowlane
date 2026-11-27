# Process Intel — Plan 3: Sign-off (Signed Process Pack) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A consultant freezes a company's To-Be design into a versioned Signed Process Pack; lane owners and an overall approver sign it in `/flowlane/intel/pack/:pack`; new versions show a diff and only changed lanes re-sign; a short PDF pack can be downloaded.

**Architecture:** `flowlane/intel/signoff/` holds pure snapshot/hash/diff functions plus pack workflow logic; one new DocType (Intel Signed Pack + child Intel Signatory); API `flowlane/intel/api/pack.py`; Vue page `frontend/src/intel/pages/PackReview.vue`. PDF via Frappe `frappe.utils.pdf.get_pdf` from a Jinja template.

**Tech Stack:** Frappe v16, hashlib sha256, Vue 3 + frappe-ui.

**Spec:** `docs/superpowers/specs/2026-11-27-process-intel-design.md` — phase P3 (§6.5, §7.4, §8 item 6).

## Global Constraints

- Branch `feat/process-intel`; plain commits, no trailers; explicit paths. Site `intel.localhost` only.
- Snapshot JSON is canonical: `json.dumps(obj, sort_keys=True, separators=(",", ":"))`, no timestamps, no DB names that change on clone (use transition fingerprints, doctype names, lane names, step_id).
- A pack in In Review / Signed / Superseded is immutable; map edits never mutate it.
- Approval valid only if `approved_hash == content_hash` at approval time.
- Governance (Plan 4) measures only Signed packs with `effective_from`; at most one Signed pack per (cycle, company) at a time (older → Superseded).
- Signatories are Desk users with role Intel Approver; lane owners picked per pack at submit, defaulted from the previous version.
- PDF target ≤ 8 pages for the demo P2P pack.

## Review Focus

1. **Tampered snapshot** (snapshot edited after review starts) → existing approvals invalid, status cannot reach Signed. Task 2 `test_tamper_invalidates_approvals`.
2. **Approver acting on a lane not assigned to them** → rejected. Task 2 `test_signatory_scope_enforced`.
3. **v1.1 changing one lane** → only that lane + Overall need approval; others carried with `carried_from`. Task 3 `test_carry_forward_unchanged_lanes`.
4. **Submitting a new version while another is In Review** → refused. Task 2 `test_single_in_review_per_scope`.
5. **Design with zero steps** → submit refused with message. Task 2 `test_empty_design_refused`.

---

### Task 1: Snapshot, hashing and diff (pure)

**Files:** Create `flowlane/intel/signoff/__init__.py`, `snapshot.py`, `diff.py`; Test `test_snapshot.py`, `test_diff.py`.

**Interfaces:**
- `snapshot.build_snapshot(map: str) -> dict` — `{"cycle", "company", "variants": [sorted], "steps": [{step_id, name, doctype, lane, intel_state}], "connections": [{from, to, kind, transition, variant, intel_state, label}]  (kind from the linked Intel Transition; R18: governance matches on (from, to, kind)), "rules": [...], "roles": [...], "gaps": [{step_id, gap_type, title, acceptance_test}], "scope": [...], "gates": [{gate, open}]}`, every list sorted deterministically.
- `snapshot.canonical(obj) -> str`; `snapshot.content_hash(snap) -> str` (sha256 hex of canonical).
- `snapshot.lane_slices(snap) -> dict[lane, dict]` — steps in lane, connections whose `from` step is in lane, rules/gaps on those steps, role rows of that lane; `snapshot.lane_hashes(snap) -> dict[lane, str]`.
- `diff.diff_snapshots(old: dict|None, new: dict) -> {"added": {...}, "removed": {...}, "changed": {...}, "changed_lanes": [lanes]}` keyed by section (steps, connections, rules, roles, gaps, scope); `old=None` → everything added.

- [ ] Steps: failing tests (`test_hash_stable_across_runs`, `test_hash_ignores_row_order`, `test_lane_hash_changes_only_for_touched_lane`, `test_diff_detects_added_connection_and_changed_gap`) → implement → pass → commit `feat(intel): pack snapshot, hashing and diff`.

### Task 2: Signed Pack DocType and workflow

**Files:** Create DocTypes `intel_signed_pack`, `intel_signatory` (child); Create `flowlane/intel/signoff/pack.py`; Test `test_pack.py`.

**Interfaces:**
- Intel Signed Pack fields: `process_map` (Link, reqd), `cycle`, `company`, `version` (Data, e.g. "1.0"), `status` (Select Draft/In Review/Signed/Superseded/Withdrawn), `snapshot` (Long Text), `content_hash`, `lane_hashes` (Long Text JSON), `previous_pack` (Link self), `change_summary` (Long Text JSON), `diagram_svg` (Long Text), `pdf` (Attach), `effective_from` (Datetime), `submitted_by`, `submitted_on`. Child `signatories` → Intel Signatory: `scope` (Data: lane name or "Overall"), `user` (Link User), `full_name`, `designation`, `status` (Pending/Approved/Rejected/Carried), `acted_on`, `comment`, `approved_hash`, `carried_from` (Link Intel Signed Pack).
- `pack.submit_for_review(map: str, signatories: list[{scope, user, designation}], diagram_svg: str) -> str` — refuses empty design, refuses when a pack for this map is In Review; builds snapshot/hashes; version = previous Signed major.minor+0.1 (first = "1.0"); `change_summary` vs previous Signed snapshot; requires one signatory per lane present in the snapshot plus one "Overall"; status In Review.
- `pack.act(pack: str, scope: str, decision: "Approve"|"Reject", comment: str="") -> dict` — session user must be that scope's signatory and have Intel Approver; recomputes `content_hash` from stored snapshot and refuses if it differs from the stored hash (tamper); stores `approved_hash`; Reject → pack status stays In Review, signatory Rejected; the consultant withdraws and submits a new version. When all signatories Approved/Carried → status Signed, `effective_from = now`, previous Signed pack for (cycle, company) → Superseded.
- `pack.withdraw(pack)` — consultant only, In Review → Withdrawn.

- [ ] Steps: failing tests (`test_submit_creates_v1`, `test_empty_design_refused`, `test_single_in_review_per_scope`, `test_signatory_scope_enforced`, `test_all_approved_signs_and_supersedes`, `test_tamper_invalidates_approvals` (edit snapshot via db.set_value → act refuses)) → implement → pass → commit `feat(intel): signed pack doctype and approval flow`.

### Task 3: Versions and carry-forward

**Files:** Modify `flowlane/intel/signoff/pack.py`; Test `test_versions.py`.

**Interfaces:** On `submit_for_review` when a previous Signed pack exists: for each lane whose `lane_hashes[lane]` equals the previous pack's, its signatory row is created `status = Carried`, `carried_from = previous`, `approved_hash` = previous signatory's; "Overall" always Pending; version increments minor (1.0 → 1.1); a structural change touching >50% of lanes increments major (→ 2.0).

- [ ] Steps: failing tests (`test_carry_forward_unchanged_lanes`, `test_overall_always_resigns`, `test_major_bump_when_most_lanes_change`) → implement → pass → commit `feat(intel): pack versions with lane carry-forward`.

### Task 4: PDF pack

**Files:** Create `flowlane/intel/signoff/pdf.py`, `flowlane/intel/templates/intel_pack.html`; Test `test_pdf.py`.

**Interfaces:** `pdf.render_pack_pdf(pack: str) -> bytes` and `@frappe.whitelist() flowlane.intel.api.pack.download_pdf(pack)` (attaches to `pdf` field and returns file url). Sections in order: cover (client, company, cycle, version, status, content_hash first 12 chars, signatories table with status/date), map page (frozen `diagram_svg`), summary line, rules, role matrix, gap register with acceptance tests, integrations/off-system steps, out of scope + assumptions, change summary (≥ v1.1). Footer on every page: "<cycle> v<version> · hash <12 chars> · page X of Y".

- [ ] Steps: failing tests (`test_pdf_renders_bytes_starting_with_pdf_header`, `test_pdf_contains_hash_and_gap_titles` via HTML render function `render_pack_html(pack)` asserting substrings) → implement → pass; manually render demo pack PDF and count pages (≤ 8) → commit `feat(intel): signed pack PDF`.

### Task 5: Pack API and review page

**Files:** Create `flowlane/intel/api/pack.py` (+ test), `frontend/src/intel/pages/PackReview.vue`, `frontend/src/intel/data/pack.js`, `frontend/src/intel/components/SubmitForReviewDialog.vue`, `PackDiff.vue`; Modify `frontend/src/router.js` (append `/intel/pack/:pack` name `IntelPack`), `frontend/src/intel/pages/DesignEditor.vue` (enable "Submit for review" → dialog: signatory per lane + Overall, pre-filled from previous pack; posts the current diagram SVG), `IntelHome.vue` (pack status per design: Draft / In Review vN / Signed vN).

**Interfaces (whitelisted):** `list_packs(map=None)`, `get_pack(pack) -> {pack fields, snapshot, signatories, my_scopes, diff}`, `submit_for_review(map, signatories, diagram_svg)`, `act(pack, scope, decision, comment)`, `withdraw(pack)`, `download_pdf(pack)`.
Page: read-only map (layoutCycle on snapshot-derived graph; differences-only toggle), sections (rules, roles, gaps, integrations, scope), signatory strip with per-scope Approve/Reject for the current user's scopes, version selector + diff view (added green, removed red strike, changed amber), PDF button.

- [ ] Steps: API tests (`test_get_pack_my_scopes`, `test_act_via_api`) → implement → `yarn test && yarn build` → Playwright: submit demo design with Administrator as all signatories, approve all, screenshot `intel-pack.png`; edit design (add gap), submit v1.1, screenshot diff `intel-pack-diff.png`; look and iterate → commit `feat(intel): pack review page`.
