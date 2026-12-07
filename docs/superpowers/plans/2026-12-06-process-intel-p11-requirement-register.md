# Process Intel — Plan 11: Requirement & gap register, two-step sign-off, client and builder views

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One requirement model per design (client × cycle). Each requirement has a never-reused ID `<CLIENT>-<CYCLE>-R<nnn>`, a catalog step code (`P2P.04.01`), a user story, a MoSCoW priority and a disposition. Each gap element `…-G<n>` has one of the 18 fix types, a tier, a size and a business reason. Process Intel proposes the fix type from step-card evidence and a senior consultant approves it (T3 is enforced). Packs are signed in two stages: A (§0–6) and B (§7, 9–12). Client and builder views are generated from the model with the standard's section numbers (0–15), and the client view can be downloaded as a PDF.

**Architecture:** New package `flowlane/intel/register/` with these modules: `ids.py` (client codes, requirement and gap IDs), `stepcodes.py` (catalog step codes), `fixtypes.py` (the fix-type table and the pure proposal function), `sections.py` + `document.py` (section registry and view model) and `migrate.py`. New DocTypes: Intel Requirement, Intel Catalog Step, Intel Client Code (child of Intel Settings), Intel Context Item (§1) and Intel Decision (§14). **Intel Gap is kept and becomes the gap element**: new fields only, and its four snapshot fields (`map_step`, `gap_type`, `title`, `acceptance_test`) are never rewritten. Snapshot schema 3 is staged (`stage: "A" | "B"`), and every snapshot key carries a "since schema" so that Plans 12 and 13 can add keys by bumping the schema. Stored snapshots are never rebuilt. Intel Signed Pack gains `stage` (`Full` | `A` | `B`), `base_pack` and `app_versions`. Governance reads only `Full` / `A` packs: a single filter, and nothing else in governance changes.

**Tech Stack:** Frappe/ERPNext/HRMS/CRM v16, Vue 3 + frappe-ui, vitest, Frappe PDF (wkhtmltopdf via `frappe.utils.pdf.get_pdf`, as `signoff/pdf.py`).

**Spec:** `docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md` §2 (principles 4, 5, 7, 8), §3 (sections 0–8, 14, views), §4 (fix types, T3 rule), §5 (IDs), §6 (story + MoSCoW + 29148 checklist), §7. Background: `research-req-standards.md` Part B (B1.5 "parked", B2 table). Builds on Plan 10 (`docs/superpowers/plans/2026-12-06-process-intel-p10-step-cards.md`) through these interfaces: `stepcard.card.get_card(doctype)`, `card.node_card(cycle, node)`, `card.customisations(card) -> [{key, kind, label, origin, source}]`, snapshot `SNAPSHOT_SCHEMA = 2` with `step_cards`, `demo/stepcard_demo.py`. Rulings R68–R78 are written into roadmap §4.9 in Task 7.

## Global Constraints

- Branch `feat/process-intel`. Plain commits with NO Co-Authored-By or session trailers. Stage explicit paths. No push.
- intel.localhost only. Tests use the `_Test Intel Co` helpers (`design/testing.py` `IntelDesignTestCase.make_design`, `signoff/test_pack.py` `PackTestCase`, `make_user`, `delete_packs`) and never commit. Demo data goes only to Demo Trading Co, and to Demo Retail Co where noted.
- **Existing signed-pack `content_hash` never changes.** Every stored pack re-hashes to its hash. Every Signed pack's design rebuilds to its hash at its own schema and stage (`test_status.test_plain_cycles_unchanged` stays green once updated to pass `stage`). Schema-1 and schema-2 builders read only legacy rows (`Intel Gap.legacy = 1`).
- Governance is on hold (consultant view only). The only governance change allowed is the `GOVERNED_STAGES` filter (Task 4). After each backend task, run `run_extraction()`, `run_mining(full=True)` and `verify()`. The result must be ok True with P2P 240/108, O2C 330/72, MFG 160/3, INV 248/30, HTP 38/8, EXP 120/10, LEAD 160/4, DEAL 100/9, identical before and after.
- Builder-only content (solution design §8, proposal basis, needs, approval metadata, touch points, element status) never enters a snapshot. The client signs business content only.
- Requirements are never deleted. A withdrawn requirement becomes `Rejected`. IDs come from a monotonic counter and are never reused. Gap elements that have a `gap_id` are withdrawn (`status = Withdrawn`), not deleted. The test and demo purge flag `intel_register_purge` is the only exception.
- Intel pages scroll inside their own root div (`h-full overflow-y-auto`), because the app shell is `h-screen overflow-hidden`.
- Plans 12 and 13 use the names defined here verbatim: DocTypes, fields, `FIX_TYPES`, `SECTIONS`, `SINCE_SCHEMA`, `GOVERNED_STAGES`, `stage_b_blockers`, `document_model`, `VIEW_SECTIONS`.

## Review Focus

1. **Migration keeps every signed pack.** Every Intel Gap row becomes a requirement and gap element (`legacy = 1`, R/G IDs, fix type mapped from `gap_type`). Afterwards every stored pack re-hashes to its `content_hash`, Signed designs rebuild at their schema to their hash, and a gap element added later does not enter a schema-2 rebuild. T3 `test_migration_keeps_pack_hashes`.
2. **T3 is enforced.** Approving an X3 / I2 / D2-at-T3 element throws unless the requirement is Must, the business reason is non-empty and the approver has *Intel Senior Consultant*. Changing the fix type, tier, size or reason after approval resets the element to Proposed. A stage-B submit with an unapproved element throws and lists its G-ID. T2 `test_t3_needs_must_reason_and_senior`.
3. **The builder view is never signed.** Editing `design_notes`, `needs`, `proposal_basis`, approval metadata or element status leaves `content_hash(build_snapshot(map, stage="B"))` unchanged. Editing story, MoSCoW, disposition, fix type, size or reason changes it. T4 `test_builder_fields_do_not_change_stage_b_hash`.
4. **Stage B never governs, stage A does.** With a signed A and a signed B on a test design, `cases.case_pack` returns the A pack (or the legacy pack by date). `list_summaries` and `known_lanes` never return or read a B pack. Signing B supersedes only earlier B packs. T4 `test_stage_b_pack_not_governed`.
5. **IDs are never reused.** If R002 is rejected, the next requirement is R003. Deleting R002 throws. If G1 is withdrawn, the next element is G2. Codes are per company (TIC vs TIC2), and changing a client code that already has requirements throws. T2 `test_ids_never_reused_rejected_kept`.

---

### Task 1: Client codes and catalog step codes

**Files:**
- Create `flowlane/flowlane_intel/doctype/intel_client_code/` (child table) and `intel_catalog_step/`.
- Create `flowlane/intel/register/{__init__.py, ids.py, stepcodes.py}`, `flowlane/intel/catalog/seed/step_codes.json` and the test `flowlane/intel/register/test_ids.py`.
- Modify `intel_settings.json` (+ Table `client_codes`), `flowlane/flowlane/doctype/flowlane_map_step/flowlane_map_step.json` (+ `intel_step_code` Data, read-only), `catalog/seed.py` (load step codes, append-only), `design/generate.py`, `design/regen.py` and `design/clone.py` (set `intel_step_code`).
- Add the patch `flowlane/patches/intel_step_codes_backfill.py` to `patches.txt`.

**Interfaces:**
- **Intel Client Code:** `company` (Link Company, reqd, unique in table) and `client_code` (Data, reqd). Validation is `ids.CODE_RE = r"^[A-Z][A-Z0-9]{1,7}$"`, and `STD` is reserved for standard tests (Plan 12). Intel Settings `validate` throws when a code is changed or removed while Intel Requirement rows exist for that company.
- `ids.client_code(company) -> str`. It throws "Set a client code for <company> in Intel Settings" when the code is missing.
- **Intel Catalog Step** (autoname `field:step_code`): `cycle` (Link Intel Cycle), `step_code` (`P2P.04.01`), `subprocess_code` (`P2P.04`), `subprocess_title`, `node` (node id, e.g. `Stock Entry·Manufacture`, `CRM Deal·Won`), `title`, `client_specific` (Check), `retired` (Check), `catalog_version` (Data; Plan 13 fills it).
- **Assignment rule (R68).** A subprocess is a business document. Subprocess numbers follow the first appearance of each member DocType in Intel Cycle Member `idx` order (01, 02, …). Step numbers within a subprocess are:
  - `.01` for the plain node;
  - sub-type nodes in member-row order (`discriminator_values` order);
  - status nodes in status `position` order.

  Example: P2P `MR=01, RFQ=02, SQ=03, PO=04, PR=05, PI=06, PE=07, SO=08`, so PO is `P2P.04.01`. Codes are computed once by the pure function `stepcodes.draft_step_codes(cycle: str, members: list[dict], status_values: dict[str, list[str]]) -> list[dict]` and committed to `step_codes.json`. Seeding is append-only: a node missing from the seed gets the next free number in its subprocess, and a new DocType gets the next subprocess. A removed node is marked `retired = 1`, and its code is never reused.
- **Client-specific nodes.** These are custom-app members, site-only statuses or sub-types, and manual steps. A catalog node that is unknown to the seed gets `<CYCLE>.<ss>.9n` with `client_specific = 1`. A manual design step gets `<CYCLE>.99.<nn>`, which is stored only on the map step.
- `stepcodes.step_code(cycle, node) -> str | None`; `stepcodes.assign_design_codes(map) -> int` (sets `Flowlane Map Step.intel_step_code` for every step, manual steps included; idempotent).

**Steps:**
- [ ] Write the failing tests:
  - `test_client_code_format_and_reserved`
  - `test_client_code_locked_once_used`
  - `test_draft_step_codes_document_order` (pure: P2P PO = `P2P.04.01`; MFG Stock Entry sub-types `MFG.06.01–.03` in member order; DEAL statuses in position order)
  - `test_seed_is_append_only` (removing a node from the input marks it retired; a new sub-type gets the next number; existing codes unchanged)
  - `test_step_codes_independent_of_site_data` (codes come from the seed, not the site graph: a site-only CRM status gets `.9n` and `client_specific`)
  - `test_design_steps_get_codes` (`make_design` → every step has `intel_step_code`; a manual step → `P2P.99.01`; clone keeps codes)
- [ ] Implement, migrate, re-extract and get the tests passing.
- [ ] Run the full suite; verify is unchanged.
- [ ] Commit `feat(intel): client codes and catalog step codes`.

### Task 2: Requirement register: IDs, fix types, proposal, approval

**Files:**
- Create `flowlane/flowlane_intel/doctype/intel_requirement/`, `flowlane/intel/register/fixtypes.py` and the tests `register/test_fixtypes.py` and `register/test_requirement.py`.
- Modify `intel_gap.json` and `intel_gap.py`, `flowlane/intel/setup.py` (`INTEL_ROLES` + `"Intel Senior Consultant"`), and `design/testing.py` (`MAP_CHILDREN` + `Intel Requirement`, `Intel Context Item`, `Intel Decision`; `delete_maps` sets `frappe.flags.intel_register_purge`).

**Interfaces:**
- **Intel Requirement** (autoname `field:req_id`; permissions as Intel Gap). Fields:
  - `req_id` (Data, unique, read-only), `seq` (Int), `process_map` (Link Flowlane Process Map), `cycle`, `company`, `client_code` (Data, read-only, set on insert);
  - `step_code` (Data), `map_step` (Link Flowlane Map Step), `lane` (Data, read-only, from `map_step.lane_role`);
  - `story` (Small Text, reqd; "As a … I want … so that …"), `moscow` (Select `Must|Should|Could|Won't`), `disposition` (Select `Fit|Config|Gap|Parked|Rejected`), `req_class` (Select `Business|Stakeholder|Solution|Transition`, default Solution; BABOK);
  - `business_reason`, `solution_note` (Small Text, one line, client-visible), `reject_reason` (reqd when Rejected), `source` (Select `Consultant|Client|Proposed from site|Migrated`), `last_gap_no` (Int, hidden).
  - `autoname` uses `ids.next_requirement_id(client_code, cycle) -> (req_id, seq)`, which calls `frappe.model.naming.getseries(f"{client}-{cycle}-R", 3)`. `on_trash` throws unless `frappe.flags.intel_register_purge` is set.
- **Intel Gap** (gap element) adds:
  - `gap_id` (Data, unique, read-only; `ids.next_gap_id(requirement) -> str`, which increments `last_gap_no` under `for_update`), `requirement` (Link Intel Requirement);
  - `fix_type` (Select of the 18 codes), `tier` (Select `T0|T1|T2|T3`), `size` (Select `0|XS|S|M|L|XL`), `business_reason`, `solution_note`;
  - `design_notes` (Long Text, builder §8), `needs` (Small Text, JSON list), `proposed_fix_type` (Data, read-only), `proposal_basis` (Small Text, read-only);
  - `approval_status` (Select `Proposed|Approved|Returned`, default Proposed), `approved_by` (Link User), `approved_on`, `approval_comment`, `legacy` (Check, read-only).
  - `status` gains the option `Withdrawn`. `acceptance_test` becomes optional (`mandatory_depends_on: legacy`).
  - For non-legacy rows, `gap_type` is set from `fixtypes.LEGACY_GAP_TYPE[fix_type]`: C3 → Custom Field, C6 → Print Format, X3 → Custom DocType, C4 → Workflow, C7 → Report, C5 → Notification, I1/I2 → Integration, else Other. `map_step` and `title` stay in sync with the requirement (`title` = behaviour in business words).
- **`fixtypes.FIX_TYPES: dict[str, FixType(code, label, tiers: tuple[str, ...], sizes: tuple[str, ...])]`** holds the 18 rows exactly as in standard §4:

  | Code | Tiers | Sizes |
  |---|---|---|
  | S0 | T0 | 0 |
  | S1 | T0 | XS |
  | P1 | T0 | XS |
  | C1 | T0 | XS, S |
  | C2 | T1 | XS |
  | C3 | T1 | XS, S |
  | C4 | T1 | S |
  | C5 | T1 | XS, S |
  | C6 | T1 | S, M |
  | C7 | T1, T2 | S, M |
  | X1 | T2 | S |
  | X2 | T2 | S, M |
  | X3 | T3 | M, L, XL |
  | I1 | T1, T2 | S, M |
  | I2 | T3 | L, XL |
  | D1 | T0 | S, M |
  | D2 | T2, T3 | M, L |
  | M1 | T2 | S (+ ongoing note) |

  Preference order = dict order. Related constants:
  - `SIZE_HOURS = {"0": 0, "XS": 1, "S": 5, "M": 16, "L": 52, "XL": 80}`
  - `default_tier(code)` returns the lowest tier, and the tier must lie within the range.
  - `size_warning(code, size) -> str | None` (outside the band is a warning; XL → "re-quote as a change request").
- **`fixtypes.NEEDS`** maps 21 business needs to codes:

  | Need | Code |
  |---|---|
  | `use_standard` | S0 |
  | `setting` | S1 |
  | `process_change` | P1 |
  | `permission` | C1 |
  | `field_mandatory` | C2 |
  | `field_property` | C2 |
  | `new_field` | C3 |
  | `approval` | C4 |
  | `alert` | C5 |
  | `assignment` | C5 |
  | `recurring` | C5 |
  | `print` | C6 |
  | `report` | C7 |
  | `ux_hint` | X1 |
  | `validation` | X2 |
  | `cross_doc_automation` | X3 |
  | `new_doctype` | X3 |
  | `integration_standard` | I1 |
  | `integration_custom` | I2 |
  | `data_import` | D1 |
  | `data_transform` | D2 |
  | `marketplace` | M1 |
- **`fixtypes.EVIDENCE_NEEDS`** maps step-card `customisations()` kinds to needs:
  - Property Setter with `reqd` → `field_mandatory`; other Property Setter → `field_property`;
  - Custom Field → `new_field`; Workflow → `approval`;
  - Notification, Assignment Rule → `alert` / `assignment`; Print Format → `print`;
  - Client Script, Field rule (JS), Button → `ux_hint`;
  - Server Script, or Rule (…) with origin Configured → `validation`;
  - Rule (…) with origin Custom, Hook, Created by code → `cross_doc_automation`;
  - Custom DocPerm, User Permission → `permission`; Webhook → `integration_standard`;
  - Naming Rule, Accounting Dimension → `setting`.
- **Pure functions:**
  - `fixtypes.needs_from_evidence(items: list[dict]) -> list[str]`.
  - `fixtypes.propose_fix_type(needs: list[str], evidence: list[dict] = ()) -> dict(code, tier, size, basis: list[str], split_hint: bool)`. The proposal is the latest code in preference order among all needs (one element must cover all of them). `basis` lists each `need → code` and each evidence item `kind label → need`. `split_hint` is set when more than one distinct code appears. Empty input gives `None`.
- `register.requirement.quality_warnings(story) -> list[str]` applies the ISO 29148 checklist: not singular (two or more "and" / "or" joining verbs), not verifiable (vague words: fast, easy, user-friendly, flexible, etc.), and no "so that".
- `register.requirement.effort_share(rows) -> dict(total_hours, must_pct, could_pct, warning)`, where `warning` is set when Must exceeds 60 % of effort.
- `register.requirement.disposition_warnings(disposition, codes) -> list[str]`: Fit with any element other than S0; Config with an element at tier T2 or above. These are warnings, not blocks.
- `register.requirement.approve_gap(gap_id, decision: "Approve" | "Return", comment="")`:
  - It requires `"Intel Senior Consultant"`.
  - For T3 it requires `moscow == "Must"` and a non-empty `business_reason` on the element (falling back to the requirement's).
  - Intel Gap `validate` resets the element to Proposed when `fix_type`, `tier`, `size` or `business_reason` change after approval.
- **APIs** in the new module `api/register.py`:
  - `list_register(map)`, which returns rows, elements, `fix_types` metadata, `effort_share` and per-row warnings;
  - `save_requirement(doc)`, `reject_requirement(name, reason)`, `save_gap_element(doc)`, `withdraw_gap_element(name)`;
  - `propose(requirement, needs, evidence_keys)`, where the evidence is resolved from `card.get_card(<step DocType>)["customisations"]` by key;
  - `approve_gap(gap_id, decision, comment)`;
  - `draft_from_site(map) -> list[proposal]`, which turns the non-Standard customisations of each design step into Config/Gap proposals with a proposed fix type and is never auto-saved.
  - Reads use `READ_ROLES`; writes use `WRITE_ROLES` (as `api/design.py`).
- `api/design.delete_gap` throws for a row with `gap_id` ("withdraw instead").

**Steps:**
- [ ] Write the failing tests.
  - `test_fixtypes.py` (pure):
    - `test_eighteen_fix_types_exactly` (codes, tiers, sizes and order equal the standard table)
    - `test_propose_single_need` (mandatory → C2, new field → C3, approval → C4, alert → C5, print → C6, validation → X2, cross-doc automation → X3)
    - `test_propose_takes_riskiest_and_hints_split`
    - `test_needs_from_step_card_evidence` (a Plan 10 `customisations()` item list → needs)
    - `test_size_band_warning`
    - `test_effort_share_must_over_60_warns`
    - `test_quality_warnings`
  - `test_requirement.py`:
    - `test_ids_never_reused_rejected_kept`
    - `test_t3_needs_must_reason_and_senior`
    - `test_approval_reset_on_change`
    - `test_gap_element_syncs_step_and_legacy_type`
    - `test_draft_from_site_uses_step_card` (a test Custom Field on a test DocType step → a Config proposal with C3)
    - `test_register_api_permissions`
- [ ] Implement and get the tests passing.
- [ ] Run the full suite; verify is unchanged.
- [ ] Commit `feat(intel): requirement register with fix types and senior approval`.

### Task 3: Migrate Intel Gap rows into the register (hashes unchanged)

**Files:**
- Create `flowlane/intel/register/migrate.py`, the patch `flowlane/patches/intel_register_migrate_gaps.py` (`patches.txt`, post_model_sync) and the test `register/test_migrate.py`.
- Modify `signoff/snapshot.py` (`_gaps` for schema ≤ 2 reads `legacy = 1` rows only).
- Modify `test_status.py` (`test_plain_cycles_unchanged` passes `stage=snap.get("stage")` to `build_snapshot`).

**Interfaces:**
- `migrate.migrate_gaps(map=None) -> dict(requirements, elements, codes_created)`. It is idempotent: rows that already have `requirement` are skipped. For every Intel Gap without a requirement:
  - it sets `legacy = 1`;
  - it ensures the company's client code (default = `Company.abbr` upper-cased and validated; otherwise the first 3 letters plus a digit), recording a note in the result;
  - it creates one Intel Requirement with `source = Migrated`, `story = title`, `moscow = Must` (it was signed scope), `disposition = Gap` and `step_code` from the map step;
  - it sets on the gap: `requirement`, `gap_id`, `fix_type = LEGACY_FIX_TYPE[gap_type]` (Custom Field → C3, Print Format → C6, Custom DocType → X3, Workflow → C4, Report → C7, Notification → C5, Integration → I1, Other → empty and flagged "fix type needed"), and `tier`, `size` and `approval_status = Proposed`.
- The migration never writes `map_step`, `gap_type`, `title` or `acceptance_test` (`frappe.db.set_value` on new fields only).
- `snapshot._gaps(map, step_ids, legacy_only: bool)`: `legacy_only = schema <= 2`.

**Steps:**
- [ ] Write the failing tests:
  - `test_migration_keeps_pack_hashes` (before and after `migrate_gaps()`: every Intel Signed Pack re-hashes to its `content_hash`; every Signed pack's design rebuilds to its hash at its schema; a new non-legacy element added afterwards does not change a schema-2 rebuild)
  - `test_migration_idempotent_and_ids`
  - `test_legacy_type_to_fix_type`
  - `test_legacy_acceptance_text_kept` (Plan 12 turns it into a draft test)
- [ ] Implement, run the patch on intel.localhost (paste counts), and get the tests passing.
- [ ] Run the full suite; verify is unchanged.
- [ ] Commit `feat(intel): migrate design gaps into the requirement register`.

### Task 4: Two-step sign-off: staged schema 3, pack stages, governance filter

**Files:**
- Create `flowlane/flowlane_intel/doctype/intel_context_item/`, `flowlane/intel/signoff/stages.py` and the test `signoff/test_stages.py`.
- Modify:
  - `signoff/snapshot.py`: `SNAPSHOT_SCHEMA = 3`, `SINCE_SCHEMA`, staged builders, `lane_slices` per stage;
  - `signoff/diff.py`: keys `requirements`, `gap_elements`, `context`;
  - `signoff/pack.py`: stage-aware;
  - `intel_signed_pack.json` / `.py`: + `stage`, `base_pack`, `app_versions`, `FROZEN_FIELDS`;
  - `api/pack.py`: `prepare_submit(map, stage)`, `submit_for_review(..., stage)`, `get_pack` adds stage/base and filters versions by stage group;
  - `govern/cases.py` `case_pack`, `api/govern.py` `list_summaries`, `govern/report.py` `pack_versions`, `api/govern_setup.py` `known_lanes`, `demo/generate.py` `_design`.
- Add the patch `flowlane/patches/intel_pack_stage_full.py`.

**Interfaces:**
- **Intel Context Item (§1):** `process_map`, `kind` (Select `Why|Outcome|Pain point`), `text`, `measure` (Data, e.g. "PO cycle time ≤ 2 days"), `sequence` (Int). It is added to `api/design.ENTITIES` as `context`.
- **Intel Signed Pack** adds:
  - `stage` (Select `Full|A|B`, default Full); the patch sets Full on every existing pack via `db.set_value`, and `content_hash` is untouched;
  - `base_pack` (Link Intel Signed Pack; B → its A);
  - `app_versions` (Long Text JSON `{app: version}` from `frappe.get_installed_apps` + `__version__`, captured at submit, frozen, never hashed).
- `snapshot.build_snapshot(map, schema=SNAPSHOT_SCHEMA, stage="A") -> dict`. Schema 1 and 2 ignore `stage` and build exactly as today.
- `snapshot.SINCE_SCHEMA = {"schema": 2, "step_cards": 2, "stage": 3, "context": 3, "base_hash": 3, "requirements": 3, "gap_elements": 3}`. A key is emitted only when `schema >= SINCE_SCHEMA[key]`. Plans 12 and 13 add keys here and raise `SNAPSHOT_SCHEMA`.
- **Stage A (§0–6)** contains: `schema`, `stage`, `cycle`, `company`, `variants`, `steps` (+ `step_code`), `connections`, `rules`, `roles`, `scope`, `gates`, `step_cards`, and `context`.
- **Stage B (§7, 9–12)** contains:
  - `schema`, `stage`, `cycle`, `company`;
  - `base_hash` (the A pack's `content_hash`);
  - `requirements`: `[{req_id, step_code, lane, story, moscow, disposition, req_class, business_reason, solution_note, reject_reason}]`;
  - `gap_elements`: `[{gap_id, req_id, behaviour, fix_type, tier, size, business_reason, solution_note}]`, excluding Withdrawn elements.
- `snapshot.lane_slices(snap)` dispatches on `snap.get("stage")`. Full/A is as today, plus `context` in Overall. For B, each lane holds its requirements and their elements; Overall holds step-less requirements and `base_hash`. Schema-1 and schema-2 slices are byte-identical to today.
- `stages.STAGE_SECTIONS = {"A": (0, 1, 2, 3, 4, 5, 6), "B": (7, 9, 10, 11, 12)}`.
- `stages.current_a_pack(map) -> str | None` returns the latest Signed A whose `content_hash` equals the A rebuild.
- `stages.stage_b_blockers(map) -> list[str]`. It reports:
  - no current signed A ("Stage A changed since it was signed: re-sign A first");
  - Config/Gap requirements without elements;
  - elements not Approved (listed by G-ID);
  - T3 violations;
  - elements with `fix_type` empty.

  Its extension point is `stages.BLOCKER_CHECKS: tuple[Callable[[str], list[str]], ...]`, which Plan 12 appends to.
- `pack.submit_for_review(map, signatories, diagram_svg="", stage="A")`. B throws on any blocker. Versions are numbered per stage group (Full/A together, B alone). `_previous_signed(cycle, company, stage)`. `_sign` supersedes only the same stage group.
- `pack.GOVERNED_STAGES = ("Full", "A")`. This is the only governance edit: the filter `stage in GOVERNED_STAGES` is added to the five reads listed in Files.

**Steps:**
- [ ] Write the failing tests:
  - `test_stage_a_snapshot_keys` (no requirements; `step_code` on steps; context present)
  - `test_stage_b_snapshot_keys_and_base_hash`
  - `test_builder_fields_do_not_change_stage_b_hash`
  - `test_stage_b_requires_current_signed_a`
  - `test_stage_b_blockers_list_gap_ids`
  - `test_stage_versions_numbered_per_group`
  - `test_stage_b_pack_not_governed`
  - `test_schema2_slices_unchanged` (stored schema-2 snapshots slice and hash as before)
  - `test_app_versions_frozen_not_hashed`
  - `test_diff_reports_requirement_changes`
- [ ] Implement, run the patch, and get the tests passing.
- [ ] Run the full suite; verify is unchanged (paste).
- [ ] Commit `feat(intel): two-step sign-off with staged snapshots`.

### Task 5: Document model, sections 0–15, decision log, client PDF

**Files:**
- Create `flowlane/flowlane_intel/doctype/intel_decision/`, `flowlane/intel/register/{sections.py, document.py}`, `flowlane/intel/templates/intel_document.html` and the test `register/test_document.py`.
- Modify `signoff/pdf.py` (+ `render_document_pdf`) and `api/register.py` (+ document endpoints).

**Interfaces:**
- **Intel Decision (§14, never signed):** `process_map`, `kind` (Select `Risk|Decision|Open question`), `text`, `decided_on` (Date), `owner_user` (Link User), `status` (Select `Open|Closed`). It is added to `api/design.ENTITIES` as `decision`.
- `sections.SECTIONS: tuple[Section(no, key, title, signed_in, client)]` holds the 16 rows from standard §3, numbered 0–15: `control`, `context`, `scope`, `flow`, `step_cards`, `settings`, `roles`, `register`, `solution`, `outputs`, `integrations`, `migration`, `tests`, `uat`, `raid`, `trace`.
- `sections.VIEW_SECTIONS = {"client": (0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13), "builder": tuple(range(16))}`. Plan 12 adds `"uat"` and `"audit"`.
- `sections.BUILDERS: dict[str, Callable[[DocContext], dict]]` registers `control`, `context`, `scope`, `flow`, `step_cards`, `settings`, `roles`, `register`, `solution` and `raid`. In this plan, §5 shows rules and gates only, with the note "settings inventory: not in scope of this version". A section without a builder renders `{"built": False, "note": "Not in scope of this version"}` and is never empty.
- `document.DocContext(map, view, a_snap, b_snap, live: bool, pack_a, pack_b)`.
- `document.document_model(map, view, pack=None) -> dict(meta, sections: [{no, key, title, signed_in, built, content}])`.
  - When `pack` is an A pack, the view is pinned to that A and its latest B (Signed or In Review), and content is read only from the snapshots.
  - Live (no `pack`) builds unsaved snapshots and sets `meta.draft = True`.
  - The builder view is always live and refuses `pack`.
  - In the client view, §7 shows each element as one line (`G1 · <behaviour> — C3 · T1 · XS`) and §8 is collapsed to each element's `solution_note`.
  - The builder view adds the full §8: `design_notes`, `touch_points(gap)` (the step DocType, its child tables, and the current `card.customisations` of that DocType), `proposal_basis`, `needs` and approval.
- `signoff.pdf.render_document_pdf(map, pack=None) -> bytes` renders the client view only.
- APIs: `api/register.get_document(map, view, pack=None)`, `download_document_pdf(map, pack=None)` (POST, as `api/pack.download_pdf`), and `save_decision` / `delete_decision` / `save_context` / `delete_context` via `api/design._save`.

**Steps:**
- [ ] Write the failing tests:
  - `test_sections_numbered_0_to_15`
  - `test_client_view_sections_and_placeholders` (sections 9, 10, 11, 12, 13 → "Not in scope of this version"; no §8 detail; no §14, §15)
  - `test_builder_view_has_all_sections_and_touch_points`
  - `test_pinned_view_reads_snapshots_only` (editing the live register after signing leaves the pinned model unchanged)
  - `test_builder_view_refuses_pack`
  - `test_client_pdf_renders` (bytes start `%PDF`; contains a requirement ID)
- [ ] Implement and get the tests passing.
- [ ] Commit `feat(intel): client and builder document views`.

### Task 6: UI: register page, document pages, staged submit, pack stages

**Files:**
- Create:
  - `frontend/src/intel/pages/RequirementRegister.vue` (route `/intel/design/:map/register`)
  - `frontend/src/intel/pages/CycleDocument.vue` (routes `/intel/design/:map/client` and `/intel/design/:map/builder`, prop `view`, query `pack`)
  - `frontend/src/intel/components/{RequirementForm.vue, GapElementForm.vue, FixTypeChip.vue, DocSection.vue, ContextPanel.vue, DecisionLog.vue}`
  - `frontend/src/intel/data/register.js` (+ `register.test.js`)
- Modify `router.js`, `DesignEditor.vue`, `SubmitForReviewDialog.vue`, `PackReview.vue` and `data/pack.js`; remove `GapPanel.vue` and replace it with `RegisterSummary.vue`.

**Behaviour:**
- **Register page.** It has filters (step, MoSCoW, disposition, approval, warnings) and a header showing the Must % of effort, with an amber warning above 60 %. Each row shows the R-ID, step code and step name, the story with any quality warnings, MoSCoW, disposition, and an element count with chips.
- **Element form.** The consultant ticks *needs* chips and *evidence* (this step's non-Standard step-card items), and the proposal is shown with its basis and a split hint. The consultant picks a fix type, and the tier and size are limited to the allowed ranges. A senior consultant gets Approve / Return buttons.
- **DesignEditor.** The Gaps tab becomes **Register** (counts by disposition plus a link). Clicking a step opens the register filtered to that step. New tabs: **Context** and **Decisions**. There are links to the client and builder views.
- **Submit dialog.** The consultant chooses Stage A or Stage B, and the B blockers are listed (the submit button stays disabled while any exist).
- **PackReview.** It shows a stage badge ("Stage A · scope & standard flow", "Stage B · requirements & tests"), renders the B requirement table, links "Client view" and "PDF", and lists versions per stage group.
- **CycleDocument.** It has a numbered table of contents and placeholders. Draft views show a "Draft — not signed" banner. The root is `h-full overflow-y-auto`.

**Steps:**
- [ ] Write vitest tests in `register.test.js`:
  - `computes must effort share`
  - `limits tiers and sizes to the fix type`
  - `client view hides builder sections`
  - `renders placeholder for unbuilt section`
  - `filters register by step code`
- [ ] Implement, then run vitest and the build.
- [ ] Take screenshots (`p11-register.png`, `p11-client.png`, `p11-builder.png`, `p11-pack-b.png`).
- [ ] Commit `feat(intel): register, client and builder view pages`.

### Task 7: Demo register, two-step packs, docs

**Files:**
- Create `flowlane/intel/demo/register_demo.py` (idempotent `setup(commit=True) -> dict`; `teardown()` removes unsigned register content under the purge flag and never removes packs).
- Modify `flowlane/intel/README.md` and roadmap §4.9 (design, as-built, rulings R68–R78).

**Content:**
- **Client codes:** DTC (Demo Trading Co) and DRC (Demo Retail Co).
- **Senior consultant:** demo user Nisha with the *Intel Senior Consultant* role.
- **Demo Trading Co P2P:**
  - Context: why = capex buying bypasses budget control. Outcomes: PO cycle ≤ 2 days, 100 % of capex POs carry a budget code, 3-way match on stock buys. Two pain points.
  - Twelve requirements:
    - Fit: MR → PO, 3-way match;
    - Config, tied to the Plan 10 Purchase Order customisations: capex flag (C3) with budget code (C3), *Required By* mandatory (C2), PO approval workflow (C4), capex print block (C6, Should), capex spend report (C7, Could);
    - Gap: capex budget check (X2) + notification (C5); supplier portal sync (I2, T3, Must, reason, approved by Nisha);
    - Parked: supplier scorecard;
    - Rejected: department-wise PO numbering (reason: naming series covers it).
  - Decisions: 2.
- **Demo Trading Co O2C:**
  - Eight requirements: credit-limit approval (C4); e-invoice via india_compliance (M1); delivery note print (C6); auto-MR from Sales Order (X3, Must, approved, matching the `intel_custom_demo` app); customer portal (Parked); one Fit; one Won't/Rejected.
- **Demo Retail Co:** O2C only, three requirements, no packs.
- **Packs:** sign Stage A and then Stage B for Trading P2P and O2C (Administrator signatories, as `generate._design`; effective now, never back-dated).
  - **Accepted effect:** the home governance cards for Trading P2P and O2C show the new A version, which has no cases yet. This is the same as any re-sign. The superseded pack keeps its exceptions, and verify numbers are unchanged.

**Steps:**
- [ ] Run setup; verify is unchanged (paste); run the full suite.
- [ ] Take screenshots of the register, client view (draft and pinned), builder view and B pack.
- [ ] Commit `feat(intel): requirement register demo and two-step packs`.
- [ ] Commit `docs(intel): requirement register and two-step sign-off`.

**README additions:** register model, ID rules, step-code rule, fix-type table pointer, the stage A/B split, views and section placeholders, and the governance filter.

**Rulings to record:**
- R68: step code = document subprocess + node order, committed seed, append-only.
- R69: Intel Gap is reused as the gap element.
- R70: legacy projection for schema ≤ 2.
- R71: `SINCE_SCHEMA` per key.
- R72: B packs are never governed.
- R73: B requires the current signed A.
- R74: Fix-type proposal: the highest-risk code needed wins, with a split hint.
- R75: Senior consultant approval for every element; T3 rule enforced at approval and at B submit.
- R76: Client codes are per company and locked once used.
- R77: App versions are frozen but not hashed.
- R78: Demo re-sign effect on governance cards.
