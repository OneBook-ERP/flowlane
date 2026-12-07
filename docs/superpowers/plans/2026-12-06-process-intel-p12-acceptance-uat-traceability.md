# Process Intel — Plan 12: Acceptance tests, UAT, traceability, build completeness

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Acceptance is defined as tests passing (standard §2.6).

- **Tests.** Each requirement and gap gets Given/When/Then tests (`<CLIENT>-<CYCLE>-T<nnn><a>`). A standard test library (`STD-<CYCLE>-T-<nn>`) is auto-drafted from catalog variants, step cards and setting values, and adopted into a design.
- **UAT.** UAT runs record entry and exit criteria, and per test the tester, date, result, evidence and defect. Optional read-only evidence comes from the site's mined document chains.
- **Audit.** A traceability chain runs step → requirement → gap → build artefact → test → result → sign-off. Build-completeness checks run over it, with an orphan-customisation finding reported as "undocumented". There is also an audit view.

**Architecture:**
- New package `flowlane/intel/acceptance/`:
  - `gherkin.py` (pure parser and validator)
  - `library.py` (standard-test drafting and adoption)
  - `uat.py` (runs, criteria, results, evidence)
  - `artefacts.py` (G-ID tag scan and manual links)
  - `completeness.py` (pure checks)
  - `trace.py` (the chain)
- New DocTypes: Intel Acceptance Test, Intel Standard Test, Intel UAT Run (+ Intel UAT Result, Intel UAT Criterion), and Intel Build Artefact.
- Tests enter the stage-B snapshot as key `tests`, with `SINCE_SCHEMA["tests"] = 4` and `SNAPSHOT_SCHEMA = 4`.
- UAT sign-off is a frozen result hash on the UAT run, not an Intel Signed Pack.
- Mining is only read (Intel Case, Intel Doc Link). Nothing here runs or changes mining, cases, checks or exceptions.

**Tech Stack:** Frappe/ERPNext/HRMS/CRM v16, Vue 3 + frappe-ui, vitest.

**Spec:**
- `docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md` §2.6, §3 (sections 12, 13, 15; UAT and audit views), §5 (test IDs, build artefact tagged with the G-ID, the four automatic checks), §6 (Gherkin), §8 (orphans reported as "undocumented").
- Research Part A §5 (entry/exit criteria; "the implementation team never marks a script as passed on a tester's behalf").
- Names from Plan 11, used verbatim:
  - DocTypes and fields: Intel Requirement (`req_id`, `seq`, `step_code`, `moscow`, `disposition`, `lane`), Intel Gap (`gap_id`, `requirement`, `fix_type`, `tier`, `status`, `legacy`, `acceptance_test`), Intel Catalog Step, `Flowlane Map Step.intel_step_code`.
  - Identifiers and helpers: `ids.client_code`, `ids.CODE_RE`, `fixtypes.FIX_TYPES`, `snapshot.SINCE_SCHEMA`, `stages.BLOCKER_CHECKS`, `stages.current_a_pack`, `sections.BUILDERS`, `sections.VIEW_SECTIONS`, `document.document_model`, `pack.GOVERNED_STAGES`, the purge flag `intel_register_purge`.
- From Plan 10: `card.get_card(doctype)` and `card.customisations(card)`, whose items look like `{key, kind, label, origin, source: {doctype, name} | {file, app}}`.

Rulings R79–R87 go to roadmap §4.10 (Task 7).

## Global Constraints

- **Git:** branch `feat/process-intel`; plain commits with NO Co-Authored-By or session trailers; stage explicit paths; no push.
- **Site and tests:** intel.localhost only. Tests use the `_Test Intel Co` helpers (`IntelDesignTestCase.make_design`, `PackTestCase`, `make_user`) and never commit. Demo data goes to Demo Trading Co only (Retail is not needed).
- **Existing signed-pack `content_hash` never changes.** Schema 1–3 snapshots build and slice exactly as before. Only schema 4 emits `tests`. Every stored pack must still re-hash to its hash.
- **Governance is on hold.** Evidence mining is read-only: Intel Case, Intel Doc Link and Intel Exception row counts and `modified` values are unchanged by any Plan 12 call.
- **Verification after each backend task:** run `run_extraction()`, `run_mining(full=True)` and `verify()`. The result must be ok True with P2P 240/108, O2C 330/72, MFG 160/3, INV 248/30, HTP 38/8, EXP 120/10, LEAD 160/4 and DEAL 100/9, identical to before.
- **Orphan customisations** are labelled "Undocumented" in data, API and UI. The words "fault", "violation" and "error" are never used for them.
- **IDs:**
  - Test IDs are never reused. Retired tests keep their ID.
  - A standard test ID (`STD-<CYCLE>-T-<nn>`) is assigned append-only per cycle.
  - `STD` can never be a client code (Plan 11 `ids`).
- **Results:** a UAT result is written only by its tester (`tester == session user`), and a consultant cannot record a pass for someone else.
- **UI:** Intel pages scroll inside their own root div (`h-full overflow-y-auto`).

## Review Focus

1. **Gherkin is validated, not free text.** A scenario needs a name and at least one Given, one When and one Then, with `And`/`But` continuing the previous keyword. Steps out of order, an empty scenario, or a second `Scenario:` throws with the line number. T1 `test_gherkin_parse_and_reject`.
2. **Only the tester records a result.** Saving a result row whose `tester` is not the session user throws (System Manager included). A tester cannot mark a test they are not assigned to, and a pass on a test with status Draft throws. T4 `test_result_only_by_tester`.
3. **Mining evidence is read-only and advisory.** `uat_evidence` lists cases whose path contains the test's `expected_chain` in order, created by the tester inside the run window. Afterwards the Intel Case, Intel Doc Link and Intel Exception counts and `max(modified)` are unchanged, and the result stays as entered (evidence never sets Pass). T4 `test_uat_evidence_read_only`.
4. **Orphan customisation is undocumented.** A Custom Field whose description carries `TIC-P2P-R001-G1` maps to that gap. A Property Setter linked by a manual artefact row maps too. An untagged Notification on a design step is reported with code `UNDOCUMENTED_CUSTOMISATION`, label "Undocumented", and the word "fault" appears nowhere. T5 `test_untagged_customisation_is_undocumented`.
5. **UAT sign-off waits for every result and the exit criteria.** Signing throws while any in-scope test is *Not run*, while an open P1 or P2 defect exists, or while a P3 has no exception note. A P3 with an exception note signs. The signed run freezes `results_hash`, and later edits throw. T4 `test_uat_sign_blocked_until_all_results`.

---

### Task 1: Gherkin parser and acceptance test records

**Files:**
- Create `flowlane/intel/acceptance/{__init__.py, gherkin.py}` and `flowlane/flowlane_intel/doctype/intel_acceptance_test/`.
- Create the tests `acceptance/test_gherkin.py` and `acceptance/test_tests.py`.
- Modify `design/testing.py` (`MAP_CHILDREN` + Intel Acceptance Test, Intel UAT Run, Intel Build Artefact) and `api/register.py` (test endpoints).

**Interfaces:**
- **Pure functions:**
  - `gherkin.parse(text) -> Scenario(name, given: list[str], when: list[str], then: list[str], lines: int)`. It raises `gherkin.GherkinError(message, line)`.
  - `gherkin.render(scenario) -> str` gives a canonical form (one keyword per line, `And` for repeats, trimmed). The canonical text is what gets hashed.
  - `gherkin.is_negative(scenario) -> bool` is true when Then contains "blocked", "is not allowed", "throws" or "cannot".
- **Intel Acceptance Test** (autoname hash; unique `(process_map, test_id)` checked in `validate`):

  | Field | Type / rule |
  |---|---|
  | `process_map` | Link |
  | `test_id` | Data, read-only |
  | `kind` | Select `Standard\|Requirement\|Gap\|Negative` |
  | `requirement` | Link Intel Requirement |
  | `gap` | Link Intel Gap |
  | `std_test` | Link Intel Standard Test |
  | `variant` | Data |
  | `step_code` | Data |
  | `title` | Data |
  | `scenario` | Text; canonicalised on save via `gherkin.render(gherkin.parse(...))` |
  | `test_data` | Small Text |
  | `expected_chain` | Small Text, JSON list of node ids, e.g. `["Purchase Order", "Purchase Receipt"]` |
  | `status` | Select `Draft\|Ready\|Retired` |
  | `negative` | Check |

- **ID rule (R79).**
  - Requirement and gap tests are numbered `<client>-<cycle>-T<seq:03d><letter>`, where the requirement's `seq` is reused (R014 → T014a, T014b, …, z, aa).
  - The next letter comes from `Intel Requirement.last_test_letter`, a new hidden Data field that is incremented under `for_update`.
  - A standard test adopted into a design keeps its library ID as `test_id`, for example `STD-P2P-T-03`.
  - `on_trash` throws (retire instead) unless the purge flag is set.
- `acceptance.tests.migrate_legacy_acceptance(map=None) -> int`. For each `legacy` Intel Gap that has `acceptance_test` text and no test yet, it creates a Draft Gap test whose scenario is built from the text: `Scenario: <title>` / `Given <step name> is in use` / `When <title>` / `Then <legacy text>`. It runs as the patch `flowlane/patches/intel_legacy_acceptance_tests.py`.
- **APIs:** `api/register.list_tests(map)`, `save_test(doc)`, `retire_test(name)`, `parse_scenario(text)`. The last returns the parsed parts or the error and its line, for the editor.

**Steps:**
- [ ] Write the failing tests:
  - `test_gherkin_parse_and_reject`
  - `test_render_is_canonical` (whitespace and case of keywords normalised; render of parse is idempotent)
  - `test_negative_detected`
  - `test_test_ids_follow_requirement`
  - `test_test_ids_never_reused` (retire T001a, next is T001b)
  - `test_legacy_acceptance_becomes_draft_test`
- [ ] Implement, migrate, and get the tests passing.
- [ ] Commit `feat(intel): gherkin acceptance tests`.

### Task 2: Standard test library: draft from catalog, step cards, settings; adopt into a design

**Files:**
- Create `flowlane/flowlane_intel/doctype/intel_standard_test/`, `flowlane/intel/acceptance/library.py` and the test `acceptance/test_library.py`.

**Interfaces:**
- **Intel Standard Test** (autoname `field:std_id`):

  | Field | Type / rule |
  |---|---|
  | `std_id` | `STD-<CYCLE>-T-<nn>` |
  | `cycle` | Link Intel Cycle |
  | `variant` | Link Intel Variant |
  | `title` | Data |
  | `scenario_template` | Text; Gherkin with placeholders |
  | `expected_chain` | Small Text, JSON |
  | `negative` | Check |
  | `source` | Select `Drafted\|Curated` |
  | `retired` | Check |
  | `catalog_version` | Data; Plan 13 fills it |

  `std_id` is assigned by `library.next_std_id(cycle)`, a monotonic series `STD-<CYCLE>-T-`.
- **Placeholders (R80).** Three forms are supported:
  - `{{setting:<Settings DocType>.<field>}}` resolves to the design's chosen value. That is Plan 13's `Intel Setting Choice.chosen_value` when present, otherwise the site value through `site_config._current_value`.
  - `{{mandatory:<DocType>}}` resolves to the mandatory fields of the frozen low-noise card, using `card.get_card(doctype)` fields with `reqd`.
  - `{{step:<step_code>}}` resolves to the catalog step title.

  The pure renderer is `library.render_template(template, values: dict) -> (text, missing: list[str])`.
- **Drafting.** `library.draft_standard_tests(cycle) -> list[dict]` is pure over its inputs, which are `catalog.variants.resolve_variant_steps`, the step cards of the variant's DocTypes, and the setting gates of the cycle. It is deterministic in this order:
  1. The default variant first, then the other variants in seed order.
  2. For each variant, one happy-path test. Given = the variant's first step and its mandatory fields; When = each step's action, in sequence; Then = the next document exists linked to the previous one; `expected_chain` = the variant's node path.
  3. For each step in the variant, one negative test for each blocking rule whose plain text is known (Plan 10 `rules` with `plain`): "Then it is blocked with '<message>'".
  4. For each setting gate that opens an edge of the variant, the Given line states the setting value.
- `library.seed_drafts(cycle) -> dict(created, kept, retired)` upserts by `(cycle, variant, title)`:
  - a matching `Curated` row is never overwritten;
  - a Drafted row that disappears from the draft is set `retired = 1`;
  - IDs are never reused.
- `library.adopt(map, variants=None) -> dict(created, refreshed, skipped)` creates `kind = Standard` Intel Acceptance Tests for each non-retired library test whose variant is in the design's variants. It renders the template with the design's values. Existing `Draft` instances are re-rendered; `Ready` instances are left alone and reported in `skipped`.
- **APIs:** `api/register.adopt_standard_tests(map)` and `api/register.list_library(cycle)`.

**Steps:**
- [ ] Write the failing tests:
  - `test_draft_one_happy_path_per_variant` (P2P: 13 variants → 13 happy paths; Standard's chain MR → PO → PR → PI → PE)
  - `test_draft_negative_from_blocking_rule` (a test DocType rule with plain text gives a negative scenario that quotes it)
  - `test_setting_placeholder_uses_site_value`
  - `test_draft_ids_deterministic_and_append_only`
  - `test_curated_not_overwritten`
  - `test_adopt_only_design_variants_and_refreshes_drafts`
- [ ] Implement and get the tests passing.
- [ ] Run `seed_drafts` for P2P and O2C on intel.localhost (paste counts).
- [ ] Commit `feat(intel): standard test library drafted from the catalog`.

### Task 3: Build artefacts: G-ID tag scan and manual links

**Files:**
- Create `flowlane/flowlane_intel/doctype/intel_build_artefact/`, `flowlane/intel/acceptance/artefacts.py` and the test `acceptance/test_artefacts.py`.

**Interfaces:**
- **Intel Build Artefact** (autoname hash):

  | Field | Type / rule |
  |---|---|
  | `process_map` | Link |
  | `gap` | Link Intel Gap |
  | `gap_id` | Data, read-only |
  | `artefact_type` | Select `Custom Field\|Property Setter\|Custom DocPerm\|Client Script\|Server Script\|Workflow\|Notification\|Assignment Rule\|Auto Repeat\|Print Format\|Report\|Webhook\|Custom App Code\|Commit\|Other` |
  | `ref_doctype` | Data |
  | `ref_name` | Data |
  | `commit_ref` | Data |
  | `found_by` | Select `Tag\|Manual` |
  | `note` | Small Text |

  Uniqueness: `(gap, ref_doctype, ref_name)`.
- **Tag convention (R81), from standard §5.**
  - `artefacts.GAP_TAG = re.compile(r"\b([A-Z][A-Z0-9]{1,7})-([A-Z0-9]{2,5})-R(\d{3,})-G(\d+)\b")`.
  - The tag appears in a text field of the record, per `artefacts.TAG_FIELDS`:

    | Record | Fields searched |
    |---|---|
    | Custom Field | `description` |
    | Client Script | `name`, `script` |
    | Server Script | `name`, `script` |
    | Workflow | `workflow_name` |
    | Notification | `name`, `subject` |
    | Assignment Rule | `name`, `description` |
    | Print Format | `name` |
    | Report | `name` |
    | Webhook | `name` |

  - Records without a free-text field (Property Setter, Custom DocPerm, User Permission, Accounting Dimension) are linked manually.
  - Commits are linked manually as `artefact_type = Commit` with `commit_ref`.
  - Custom-app code items (`source.file`) are tagged by a comment containing the G-ID on the item's source line range. They are found by reading the file text, never by importing it.
- `artefacts.pure_tags(text) -> list[str]` is pure.
- `artefacts.design_customisations(map) -> list[dict]` collects `card.customisations(card.get_card(dt))` for every distinct step DocType of the design, deduplicated by `(kind, source)`.
- `artefacts.scan(map) -> dict(tagged: int, unknown_ids: list[str])` upserts `found_by = Tag` rows. A tag naming a G-ID that is not in this design is reported in `unknown_ids` and not linked. Tag rows that are no longer found are removed. Manual rows are kept.
- `artefacts.link(gap_id, ref_doctype, ref_name, artefact_type, note="")` and `artefacts.unlink(name)`.
- **APIs:** `api/register.scan_artefacts(map)`, `link_artefact(...)`, `unlink_artefact(name)`, and `untagged_customisations(map)`. The last one gives the builder view one-click link suggestions.

**Steps:**
- [ ] Write the failing tests:
  - `test_pure_tags`
  - `test_scan_links_tagged_custom_field` (a test Custom Field on a step DocType with `TIC-P2P-R001-G1` in its description)
  - `test_manual_link_property_setter`
  - `test_unknown_gap_id_reported_not_linked`
  - `test_rescan_removes_stale_tag_rows_keeps_manual`
- [ ] Implement and get the tests passing.
- [ ] Commit `feat(intel): build artefacts tagged with gap ids`.

### Task 4: UAT runs: criteria, results, read-only mining evidence, sign-off

**Files:**
- Create `flowlane/flowlane_intel/doctype/{intel_uat_run, intel_uat_result, intel_uat_criterion}/`, `flowlane/intel/acceptance/uat.py` and the test `acceptance/test_uat.py`.

**Interfaces:**
- **Intel UAT Run** (autoname `field:run_id`, value `<CLIENT>-<CYCLE>-UAT<n>` from the series):

  | Field | Type / rule |
  |---|---|
  | `process_map` | Link |
  | `run_id` | Data |
  | `title` | Data |
  | `environment` | Data; site URL |
  | `window_from`, `window_to` | Date |
  | `status` | Select `Planned\|In Progress\|Completed\|Signed\|Abandoned` |
  | `criteria` | Table Intel UAT Criterion |
  | `results` | Table Intel UAT Result |
  | `business_owner` | Link User; must have Intel Approver |
  | `signed_on` | Datetime |
  | `results_hash` | Data |
  | `a_pack`, `b_pack` | Link Intel Signed Pack; frozen at start |

- **Intel UAT Criterion:** `kind` (Select `Entry|Exit`), `text`, `auto_key` (Data; empty means manual), `met` (Check), `evidence` (Small Text), `checked_by` (Link User).
- **Intel UAT Result:** `test` (Link Intel Acceptance Test), `test_id`, `tester` (Link User), `tested_on` (Date), `result` (Select `Not run|Pass|Fail|Blocked`), `evidence` (Small Text), `attachment` (Attach), `defect_ref` (Data), `defect_severity` (Select `|P1|P2|P3|P4`), `defect_open` (Check), `exception_note` (Small Text), `mined_evidence` (Small Text JSON, read-only).
- **Default criteria (R82).** `uat.DEFAULT_CRITERIA` is created on insert.
  - Entry (auto):
    - `a_signed`: current A pack signed (`stages.current_a_pack`);
    - `b_signed`: a Signed B whose `base_hash` is that A;
    - `gaps_built`: every non-withdrawn element has status Built or Verified and at least one artefact;
    - `tests_ready`: every in-scope test is Ready.
  - Entry (manual): `testers_named`, `test_data_ready`.
  - Exit (auto):
    - `all_results`: no Not run;
    - `no_open_p1_p2`;
    - `p3_excepted`: every open P3 has `exception_note`.
  - Exit (manual): `business_owner_accepts`.
  - `uat.evaluate_criteria(run) -> list[dict(key, met, detail)]` evaluates the auto criteria. The pure core is `uat.exit_findings(results: list[dict]) -> list[str]`.
- `uat.start(run)`:
  - throws when an entry criterion is unmet;
  - freezes `a_pack` and `b_pack`;
  - creates one result row (Not run) per Ready test whose `test_id` is in the B snapshot's `tests`;
  - assigns `tester` from a provided map.
- `uat.record(run, test_id, result, evidence="", defect_ref="", defect_severity="", exception_note="")`:
  - only the row's tester may call it;
  - Pass needs a Ready test;
  - Fail or Blocked needs `defect_ref`.
- **Evidence (R83).** `uat.uat_evidence(run, test_id) -> list[dict(case, anchor, path, first_ts)]` reads only.
  - The pure core is `uat.chain_observed(expected: list[str], path: list[str]) -> bool` (ordered subsequence).
  - The query covers Intel Case rows of the design's cycle and company with `first_ts` inside the run window whose anchor document `owner` is the tester. `path` is split from `path_signature` exactly as `govern/cases.py` `signature()` writes it.
  - The result is stored in `mined_evidence` as a suggestion and never changes `result`.
  - When mining has not run since `window_from` (`Intel Settings.last_mined_at`), it returns `[]` plus the note "mine the UAT site first".
- `uat.sign(run)`:
  - only `business_owner` may sign;
  - throws on unmet exit criteria;
  - sets `results_hash = content_hash` of the sorted canonical result rows (`test_id`, `result`, `defect_ref`, `defect_severity`, `exception_note`);
  - sets status Signed. After that, `validate` freezes results.
- **APIs:** `api/register.list_runs(map)`, `save_run(doc)`, `start_run(run, testers)`, `record_result(...)`, `find_evidence(run, test_id)`, `sign_run(run)`.

**Steps:**
- [ ] Write the failing tests:
  - `test_entry_criteria_block_start`
  - `test_start_freezes_packs_and_rows`
  - `test_result_only_by_tester`
  - `test_fail_needs_defect`
  - `test_chain_observed_subsequence` (pure)
  - `test_uat_evidence_read_only`
  - `test_uat_sign_blocked_until_all_results`
  - `test_signed_run_frozen`
- [ ] Implement and get the tests passing.
- [ ] Run verify; it must be unchanged.
- [ ] Commit `feat(intel): uat runs with criteria, results and mined evidence`.

### Task 5: Build completeness, traceability, schema 4, stage-B blockers

**Files:**
- Create `flowlane/intel/acceptance/{completeness.py, trace.py}` and the tests `acceptance/test_completeness.py` and `acceptance/test_trace.py`.
- Modify:
  - `signoff/snapshot.py`: `SINCE_SCHEMA["tests"] = 4`, `SNAPSHOT_SCHEMA = 4`, the stage-B `tests` builder, and lane slices placing `tests` on the requirement's lane, with standard tests in Overall;
  - `signoff/diff.py`: the `tests` key `("test_id",)`;
  - `signoff/stages.py`: append to `BLOCKER_CHECKS`.

**Interfaces:**
- **Snapshot.** The stage-B `tests` key is `[{test_id, kind, req_id, gap_id, std_id, step_code, title, scenario, test_data, negative}]`. It includes Ready tests only, excludes Retired ones, and uses the canonical `scenario`. `expected_chain` is builder-only and never hashed.
- **Pure completeness check.** `completeness.check(model: dict) -> list[Finding(code, ref, message, severity)]`, where `model = completeness.collect(map)` gathers requirements, elements, artefacts, tests, latest results and `design_customisations`. The codes are:

  | Code | Meaning |
  |---|---|
  | `MUST_WITHOUT_TEST` | Must and not Rejected/Parked with no Ready test |
  | `GAP_WITHOUT_TEST` | Element not withdrawn with no test linked by `gap` |
  | `GAP_WITHOUT_ARTEFACT` | |
  | `UNDOCUMENTED_CUSTOMISATION` | A Configured/Custom item of a design step that no artefact row covers; message "Undocumented: <kind> <label> (<source>)" |
  | `TEST_WITHOUT_RESULT` | Only for the latest non-abandoned UAT run |
  | `T3_WITHOUT_APPROVAL` | Defence in depth |

  Severity is `blocker` or `info`. `UNDOCUMENTED_CUSTOMISATION` is always `info`.
- **Stage-B blockers.** `completeness.stage_b_findings(map) -> list[str]` is appended to `stages.BLOCKER_CHECKS`. It blocks B on `MUST_WITHOUT_TEST` and `GAP_WITHOUT_TEST` only, because artefacts and results come later.
- **Traceability.** `trace.trace_rows(map) -> list[dict]`. There is one row per (requirement, element, test), with the requirement-only and step-only rows kept. Each row holds:
  - `step_code`, `step_name`;
  - `req_id`, `moscow`, `disposition`;
  - `gap_id`, `fix_type`, `tier`, `approval_status`;
  - `artefacts: [label]`;
  - `test_ids`;
  - `latest_result: {run_id, result, tested_on}`;
  - `signed: {a_version, b_version, uat_run}`.

  `b_version` is the latest Signed B whose snapshot contains the `req_id`. Steps of the design with no requirement still appear, as "Standard, no requirement".
- `trace.to_csv(rows) -> str`.
- **Sections and views.**
  - Register in `sections.BUILDERS`: `tests` (§12, Gherkin with test data), `uat` (§13, criteria plus result summary of the latest run, signature) and `trace` (§15 rows plus completeness findings).
  - `sections.VIEW_SECTIONS["uat"] = (12, 13)` and `sections.VIEW_SECTIONS["audit"] = (15,)`.
- **APIs:** `api/register.get_completeness(map)`, `get_trace(map)` and `download_trace_csv(map)`.

**Steps:**
- [ ] Write the failing tests:
  - `test_must_without_test`
  - `test_gap_without_test_and_artefact`
  - `test_untagged_customisation_is_undocumented`
  - `test_test_without_result_only_latest_run`
  - `test_stage_b_blocked_by_missing_tests`
  - `test_schema4_tests_in_stage_b` (schema-3 packs re-hash unchanged; `expected_chain` edits do not change the B hash)
  - `test_trace_chain_complete` (a requirement with element, artefact, test, result and signed packs gives one full row)
  - `test_trace_lists_uncovered_steps`
- [ ] Implement and get the tests passing.
- [ ] Run the full suite; verify is unchanged.
- [ ] Commit `feat(intel): traceability and build completeness`.

### Task 6: UI: tests editor, UAT page, audit view

**Files:**
- Create the pages:
  - `frontend/src/intel/pages/AcceptanceTests.vue`, route `/intel/design/:map/tests`
  - `frontend/src/intel/pages/UatRuns.vue`, route `/intel/design/:map/uat`, with `?run=`
  - `frontend/src/intel/pages/AuditView.vue`, route `/intel/design/:map/audit`
- Create the components `frontend/src/intel/components/{GherkinEditor.vue, UatResultGrid.vue, CriteriaList.vue, TraceTable.vue, CompletenessPanel.vue}`.
- Create `frontend/src/intel/data/acceptance.js` and its test `acceptance.test.js`.
- Modify `router.js`, `RequirementRegister.vue` (test count per row; "Add test"), `CycleDocument.vue` (§12, §13 and §15 now render) and `DesignEditor.vue` (links: Tests, UAT, Audit).

**Behaviour:**
- **Gherkin editor.** It highlights keywords and validates live through `parse_scenario`, showing the error with its line. It also has a test-data box and an expected-chain picker over design steps.
- **Library adoption.** An "Adopt standard tests" button shows the created, refreshed and skipped counts.
- **UAT page.**
  - Runs list, then run detail with entry/exit criteria (auto ones read-only, with their detail).
  - A results grid where only the current user's rows are editable.
  - A "Find evidence" button per row that shows mined chains as links to the documents.
  - A Sign button for the business owner.
- **Audit view.**
  - Completeness tiles by code ("Undocumented" in grey, not red).
  - A trace table with filters (step, MoSCoW, has gap, missing test, missing artefact, result) and a CSV download.
  - An untagged-customisation list with a "Link to gap" action.
- **Scrolling.** Root `h-full overflow-y-auto`.

**Steps:**
- [ ] Write vitest tests:
  - `groups findings by code`
  - `undocumented is info not error`
  - `editable only own result rows`
  - `trace filters missing tests`
  - `gherkin keyword highlighting`
- [ ] Implement, then run vitest and the build.
- [ ] Take screenshots: `p12-tests.png`, `p12-uat.png`, `p12-audit.png`.
- [ ] Commit `feat(intel): tests, uat and audit pages`.

### Task 7: Demo tests, artefacts, UAT run; docs

**Files:**
- Create `flowlane/intel/demo/acceptance_demo.py` with an idempotent `setup(commit=True)` and `teardown()`.
- Modify `flowlane/intel/README.md` and roadmap §4.10, which records the design, as-built notes and rulings R79–R87.

**Content (Demo Trading Co, P2P and O2C):**
- Adopt the standard tests.
- Write one or two Gherkin tests per Must requirement and per element, using the Plan 11 demo IDs (DTC-P2P-R003…, DTC-O2C-R004…), with negatives for the capex budget check.
- Tag the Plan 10 Purchase Order customisations:
  - `custom_capex` and `custom_budget_code` descriptions → `DTC-P2P-R003-G1`;
  - Server Script name prefix → `DTC-P2P-R005-G1`;
  - Notification subject → `DTC-P2P-R005-G2`;
  - Client Script comment → its X1/C3 element;
  - Property Setter `schedule_date.reqd` → manual link to the C2 element.
- Leave the Assignment Rule untagged, so the audit view shows one "Undocumented" item.
- Link the O2C X3 element to the `intel_custom_demo` hook as Custom App Code.
- Mark the elements Built.
- If tagging changed the A rebuild hash, re-sign A. Then re-sign B (schema 4, with tests).
- Create UAT run `DTC-P2P-UAT1`:
  - window 2026-11-17 to 2026-11-30, testers = existing demo users;
  - results: mostly Pass, one Fail with defect `DEF-101` P2 (fixed later → re-test Pass), one P3 open with an exception note;
  - mined evidence found for the standard path from existing demo cases;
  - signed by the business owner.
- Leave the O2C UAT run In Progress, with two Not run, to show the exit criteria blocking.

**Steps:**
- [ ] Run setup.
- [ ] Run verify; it must be unchanged (paste).
- [ ] Run the full suite.
- [ ] Take screenshots.
- [ ] Commit `feat(intel): acceptance, uat and audit demo`.
- [ ] Commit `docs(intel): acceptance tests, uat and traceability`.

**Rulings for roadmap §4.10:**
- R79: test IDs reuse the requirement number plus a letter; standard instances keep their STD ID.
- R80: template placeholders.
- R81: the G-ID tag convention, with manual links for records without free text.
- R82: default entry and exit criteria (no open P1/P2; P3 needs an exception).
- R83: mining evidence is advisory and read-only.
- R84: UAT sign-off is a results hash on the run, not a pack.
- R85: B is blocked only by missing tests.
- R86: standard tests go to Overall in lane slices.
- R87: orphans are reported as Undocumented, severity info.
