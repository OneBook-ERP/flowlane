# Process Intel — Plan 4: Governance (capture, mining, conformance, exceptions, audit) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After go-live, the site records what happens to P2P documents, mines the links between them, measures every case against the company's signed pack in force (paths, roles, approvals), keeps an exception register with justifications, and shows Actual / Compare views plus an exportable audit pack.

**Architecture:** `flowlane/intel/govern/` — capture (doc_events hook), backfill, link miner, case builder + three checks, stats, audit export; `flowlane/intel/demo/` — planted-data generator with ground truth. DocTypes per spec §6.6. API `flowlane/intel/api/govern.py`; Vue pages `GovernView.vue`, `IntelSetup.vue`.

**Tech Stack:** Frappe v16 (doc_events, scheduler, background jobs), ERPNext v16 mappers for generating demo documents, Vue 3 + frappe-ui, layoutCycle.

**Spec:** `docs/superpowers/specs/2026-11-27-process-intel-design.md` — phase P4 (§6.6, §7.5, §8 items 7–8, §9).

## Global Constraints

- Branch `feat/process-intel`; plain commits, no trailers; explicit paths. Site `intel.localhost` only.
- `Intel Settings.enable_event_capture` default 0; capture off → zero Intel Event writes.
- Capture must never break a user's save: wrap in try/except → `frappe.log_error`, never raise.
- Cases measured against the Signed pack **in force for the anchor's company at the anchor's creation time** (`effective_from <= anchor.creation`, latest such). No pack → case `unmeasured`, no exceptions.
- Mining reads snapshot tables in pages; page loads never query transactions.
- Visibility: Process Analyst sees user names; Lane Manager (`visibility_mode = Lane-masked`) sees names only for own lane (Intel User Lane), others shown as lane name.
- Demo acceptance: mined distributions within ±2 percentage points of planted ground truth per company; planted role violations and approval bypasses detected exactly (same document names).

## Review Focus

1. **A document saved while capture is on and the hook hits an error** → document saves, error logged. Task 2 `test_capture_error_never_blocks_save`.
2. **Mining run twice over the same window** → no duplicate Doc Links / Cases / Exceptions; justified exceptions keep their status. Task 3 `test_mining_idempotent`, Task 5 `test_rerun_preserves_justification`.
3. **Anchor created before the company's first signed pack** → unmeasured, not failing. Task 5 `test_case_before_first_pack_unmeasured`.
4. **User with no Intel User Lane acting on a document** → Role exception "unmapped user". Task 5 `test_unmapped_user_role_exception`.
5. **Approval rule not machine-checkable** → no Approval exception; case notes "approval not checked". Task 5 `test_uncheckable_rule_skipped`.

---

### Task 1: Governance DocTypes

**Files:** Create in `flowlane/flowlane_intel/doctype/`: `intel_user_lane`, `intel_event`, `intel_doc_link`, `intel_import_source`, `intel_case`, `intel_exception`, `intel_edge_stat`, `intel_node_stat`. Test `flowlane/intel/govern/test_doctypes.py`.

**Interfaces (fields exactly as spec §6.6 plus):**
- Intel User Lane: `user` (Link User, reqd), `lane` (Data, reqd), `company` (Link Company), `valid_from` (Date).
- Intel Event: `ref_doctype`, `ref_name`, `company`, `event` (Select Created/Submitted/Cancelled/Amended/State Changed/Manual/Imported), `ts` (Datetime), `user`, `lane`, `ts_quality` (Exact/Approx), `source` (System/Manual/Import), `workflow_state`, `note`. DB indexes on (ref_doctype, ref_name) and (ts). Unique logical key for backfill/import dedupe: (ref_doctype, ref_name, event, ts, source).
- Intel Doc Link: `from_doctype`, `from_name`, `to_doctype`, `to_name`, `transition`, `company`; unique (from_doctype, from_name, to_doctype, to_name).
- Intel Case: `pack`, `company`, `cycle`, `anchor_doctype`, `anchor_name`, `status` (Measured/Unmeasured), `path_signature` (Small Text), `path_ok`, `roles_ok`, `approvals_ok`, `conforms`, `deviations` (JSON), `notes`, `first_ts`, `last_ts`; unique (cycle, anchor_doctype, anchor_name).
- Intel Exception: `pack`, `company`, `case`, `exception_type` (Path/Role/Approval), `transition`, `expected`, `actual`, `ref_doctype`, `ref_name`, `user`, `lane`, `ts`, `status` (Unreviewed/Justified/Rejected/Accepted into design), `justification`, `reviewed_by`, `reviewed_on`, `fingerprint` (unique — sha1 of case+type+ref+transition/expected) so re-runs upsert.
- Intel Edge Stat / Node Stat: `pack`, `company`, `period` (Data "YYYY-MM"), `from_doctype`, `to_doctype` (edge) / `doctype` (node), `count`, `median_hours`, `p90_hours` (edge), `waiting`, `rework_count` (node).
- Permissions: Process Analyst + System Manager read/write on Exception (review), read on others; Intel Consultant read; Lane Manager read.

- [ ] Steps: tests (`test_event_dedupe_key`, `test_exception_fingerprint_unique`) → implement → migrate → pass → commit `feat(intel): governance doctypes`.

### Task 2: Capture hook, manual events, imports

**Files:** Create `flowlane/intel/govern/capture.py`, `manual.py`, `imports.py`; Modify `flowlane/hooks.py` (`doc_events = {"*": {"after_insert": ..., "on_submit": ..., "on_cancel": ..., "on_update": ...}}` merged with any existing doc_events); Test `test_capture.py`, `test_imports.py`.

**Interfaces:**
- `capture.on_after_insert(doc, method)`, `on_submit`, `on_cancel`, `on_update` — exit fast unless `enable_event_capture` (cached via `frappe.cache`) and `doc.doctype` ∈ union of Intel Cycle members (cached). after_insert → Created (Amended when `amended_from`); on_update → State Changed when `workflow_state` changed (`doc.has_value_changed("workflow_state")`). Lane from Intel User Lane for (user, company) else blank. Wrapped in try/except → `frappe.log_error`.
- `manual.add_manual_event(ref_doctype, ref_name, note, ts, lane, channel) -> str` (source Manual).
- `imports.import_csv(source: str, file_url: str) -> {"imported", "unmatched": [rows]}` — maps columns per `column_map` JSON (`{"ref": col, "ts": col, "note": col, "user_or_lane": col}`), matches `target_doctype` by `match_field`, creates Imported events (dedupe key).

- [ ] Steps: tests (`test_capture_off_writes_nothing`, `test_capture_on_writes_created_and_submitted`, `test_capture_error_never_blocks_save` (patch insert to raise), `test_workflow_state_change_event`, `test_import_matches_and_reports_unmatched`) → implement → pass → commit `feat(intel): event capture, manual events and CSV import`.

### Task 3: Backfill and link mining

**Files:** Create `flowlane/intel/govern/backfill.py`, `links.py`; Test `test_backfill.py`, `test_links.py`.

**Interfaces:**
- `backfill.run_backfill(since: str|None=None) -> dict` — for every cycle member doctype: Created from `creation` (Exact), Submitted/Cancelled from `tabVersion` docstatus changes when present (Exact) else `modified` for docstatus 1/2 (Approx), Amended from `amended_from`. Dedupe via event key.
- `links.mine_links(since: str|None=None) -> dict` — for each active Intel Transition with `link_child_doctype`+`link_field` (Mapper kinds) and each Link Spec kind (Payment Reference: `Payment Entry Reference` rows filtered by `reference_doctype`; Return: `return_against`; Amend: `amended_from`): `SELECT parent, <field>` joined to the parent's `docstatus` (≠ 2 for target) and `modified >= since`, write Intel Doc Link with the transition fingerprint and target's company. Incremental by `modified`.

- [ ] Steps: tests on generated mini data (create MR→PO→PR→PI→PE via ERPNext mappers in test setup using the demo helpers from Task 4 — if Task 4 not yet merged, create minimal records with `frappe.get_doc` and `ignore_mandatory`): `test_backfill_created_exact_submitted_approx`, `test_links_po_pr_pi_pe`, `test_mining_idempotent` → implement → pass → commit `feat(intel): backfill and link mining`.

### Task 4: Demo generator with ground truth

**Files:** Create `flowlane/intel/demo/__init__.py`, `masters.py`, `generate.py`, `ground_truth.py`; Test `flowlane/intel/demo/test_generate_small.py` (small N).

**Interfaces:**
- `generate.run(companies=("Demo Trading Co", "Demo Retail Co"), months=6, p2p_per_company=120, seed=42) -> dict` (ground truth) — creates second company if missing (INR, India), masters (items stock + service, suppliers ×6, warehouses, users: Ravi (Purchase), Meena (Accounts), Arjun (Stock), Neha (unmapped), Priya (Purchase Manager), plus Intel User Lane rows), a Workflow on Purchase Order "PO Approval" (Draft → Pending Approval → Approved; condition `doc.grand_total > 50000` allowed Purchase Manager), then P2P chains via ERPNext mappers with planted mix per company:
  - Demo Trading Co: 62% MR→PO, 21% SO→PO, 17% direct PO; 22% PO→PI without PR; 6% PI cancel & amend; 70% paid via PE against PI, 10% advance PE against PO.
  - Demo Retail Co: 80% MR→PO, 20% direct PO; 0% skip PR; 3% returns.
  - Planted violations: 5 POs submitted by Arjun (Stock lane) in Demo Trading Co; 4 POs > 50,000 submitted without passing "Approved" state (workflow bypass via `db_set`) — names recorded.
  - Backdates `creation`, `modified`, `posting_date`/`transaction_date` over `months`, and writes Intel Events directly (capture disabled during generation) with planted timestamps; per-hop delays drawn from fixed distributions (PO→PR median 7 days in Trading, 3 in Retail).
  - Then creates both companies' To-Be designs (Trading: Standard + Make-to-order direct + Advance payment; Retail: Standard), suggests rules/roles, submits and approves packs (Administrator as all signatories) with `effective_from` set to the start of the generated window.
  - Writes ground truth JSON to `sites/intel.localhost/private/files/intel_ground_truth.json` and returns it: per company counts per transition, start mix %, skip-PR %, rework %, list of planted role-violation PO names, list of planted approval-bypass PO names, median delays.
- Command: `bench --site intel.localhost execute flowlane.intel.demo.generate.run`.

- [ ] Steps: small-N test (`test_generate_small_creates_chains_and_truth`, N=6) → implement → pass; run full generation once; commit `feat(intel): demo data generator with ground truth`.

### Task 5: Cases, conformance checks, exceptions

**Files:** Create `flowlane/intel/govern/cases.py`, `checks.py`; Test `test_cases.py`, `test_checks.py`.

**Interfaces:**
- `cases.build_cases(cycle: str, since: str|None=None) -> dict` — per anchor doc (cycle anchor doctype) plus orphan member docs with no path to an anchor: walk Intel Doc Links both ways (BFS over member doctypes), collect transitions used (+ `__new__` for docs without inbound link), pick pack in force (company, anchor creation), upsert Intel Case.
- `checks.check_paths(case, pack_snapshot) -> list[exception dict]` — a used transition is a deviation when its (from_doctype, to_doctype, kind) pair is not among the snapshot connections' (from, to, kind) — match by pair, never by fingerprint (ruling R18).
- `checks.check_roles(case, pack_snapshot) -> list` — for Created/Submitted/Cancelled events on case docs: user's lane (Intel User Lane at event ts) must be in snapshot roles for (doctype, action); unmapped user → exception "unmapped user".
- `checks.check_approvals(case, pack_snapshot) -> list` — for machine-checkable Approval rules: docs of that doctype meeting `rule_field rule_op rule_value` must have a State Changed event to the approval's next_state by a user in `approving_lane` before their Submitted event; otherwise exception (missing / wrong lane / after submit). Non-checkable rules → case note "approval not checked".
- `checks.run_checks(cycle, since=None) -> dict` — runs all three per Measured case, upserts Intel Exception by fingerprint (never resets a reviewed status), sets case flags.

- [ ] Steps: tests (`test_path_exception_for_skip_pr_when_not_designed`, `test_no_exception_when_designed`, `test_unmapped_user_role_exception`, `test_role_violation_detected`, `test_approval_bypass_detected`, `test_uncheckable_rule_skipped`, `test_case_before_first_pack_unmeasured`, `test_rerun_preserves_justification`) → implement → pass; then on full demo data assert planted violations detected exactly (script, include output in report) → commit `feat(intel): cases and conformance checks`.

### Task 6: Stats, mining job, schedule

**Files:** Create `flowlane/intel/govern/stats.py`, `job.py`; Modify `flowlane/hooks.py` (`scheduler_events`: `daily` → `flowlane.intel.govern.job.scheduled_mine` which respects `mining_schedule`); Test `test_stats.py`, `test_job.py`.

**Interfaces:**
- `stats.compute_stats(cycle, company=None) -> dict` — Edge Stat per (pack, company, month, from, to): count of Doc Links, median/p90 hours between upstream Submitted (fallback Created) and downstream Created, Exact events only when `exact_only=True`; Node Stat: count, waiting (submitted docs of that doctype with no outbound link and age > 3 days), rework_count (Amended events).
- `job.run_mining(full: bool=False) -> dict` — backfill (first run only), mine_links, build_cases, run_checks, compute_stats for each cycle; records duration; enqueued via `job.enqueue_mining()` (job_id dedupe).
- Ground-truth check script `flowlane.intel.demo.verify.verify(path) -> dict` comparing mined numbers to ground truth (±2pp) — used in report.

- [ ] Steps: tests (`test_median_delay`, `test_waiting_count`, `test_job_runs_end_to_end_small`) → implement → pass; run `run_mining(full=True)` on demo data, run `verify` and paste results → commit `feat(intel): stats and scheduled mining job`.

### Task 7: Governance API and pages

**Files:** Create `flowlane/intel/api/govern.py` (+ test), `flowlane/intel/govern/audit.py`, template `flowlane/intel/templates/intel_audit.html`; Frontend: `frontend/src/intel/pages/GovernView.vue`, `IntelSetup.vue`, `frontend/src/intel/data/govern.js`, components `ExceptionRegister.vue`, `CompareLegend.vue`, `StatTiles.vue`; Modify `router.js` (append `/intel/govern/:pack` name `IntelGovern`, `/intel/setup` name `IntelSetup`), `IntelHome.vue` (per design: conformance %, exceptions unreviewed, link to govern; Setup link).

**Interfaces (whitelisted):**
- `get_governance(pack, period_from=None, period_to=None) -> {"pack", "graph" (signed snapshot graph shape), "edge_stats", "node_stats", "headline": {"cases", "measured", "conforming_pct", "path_pct", "role_pct", "approval_pct", "exceptions_open"}, "deviation_edges": [{from,to,count,transition}]}` — deviation edges = mined transitions not in the pack (drawn orange in Compare).
- `list_exceptions(pack, type=None, status=None, page=0)`, `review_exception(name, status, justification)` (Process Analyst; Accepted into design adds an Intel Scope Item "Change request: …" to the design map for the next version), `get_documents(pack, from_doctype, to_doctype)` (doc list for an edge, Desk links).
- `audit.export_audit(pack, period_from, period_to, fmt: "pdf"|"csv") -> file_url` — pack version + hash, period, headline rates, exceptions with status/justification, data quality (exact vs approx, manual, imported counts); one section per pack version when the period spans versions.
- Setup API: `get_setup()`, `set_capture(enabled)`, `run_backfill_now()`, `save_user_lane(doc)`, `suggest_user_lanes()` (from roles → family), `save_import_source(doc)`, `upload_import(source, file_url)`, `add_manual_event(...)`, `run_mining_now()`.
- Visibility masking applied server-side in `list_exceptions` / `get_documents` per `visibility_mode` and caller's roles.
- GovernView: toggle Actual / Compare over the signed map (layoutCycle on pack graph + deviation edges merged in; thickness = count; labels count · median days; Compare colours blue = designed & used, orange = not designed, grey dashed = designed unused), headline tiles, exception register (filters, review drawer with justification), Export audit (PDF/CSV), period filter.
- IntelSetup: capture toggle + backfill status, user → lane table with suggest, import sources (upload CSV + column map), manual event form, "Run mining now".

- [ ] Steps: API tests (`test_governance_headline_shape`, `test_masking_for_lane_manager`, `test_review_accepted_adds_change_request`) → implement → `yarn test && yarn build` → Playwright on demo data: screenshots `intel-govern-actual.png`, `intel-govern-compare.png`, `intel-exceptions.png`, `intel-setup.png`; export audit PDF; look and iterate → commit `feat(intel): governance views, exception register and audit export`.
