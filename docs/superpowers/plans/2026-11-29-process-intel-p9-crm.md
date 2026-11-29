# Process Intel — Plan 9: Frappe CRM (Lead management + Deal pipeline, E3 status cycles)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lead management (`LEAD`) and Deal pipeline (`DEAL`) work end to end (explore → design → sign → govern) on intel.localhost with the `crm` app, through engine extension E3: a document's statuses are steps and its status moves are transitions.

**Architecture:** E3 on top of E1 node ids (`DocType·status`): status nodes read from the site's status records, a seeded status-log spec, a `Status Change` transition kind read from CRM's status change log at case build (never stored as Doc Links), cross-document links attached at the moment the target was born, an owner-based company rule. Then catalogue data, UI layout, demo data.

**Tech Stack:** Frappe/ERPNext/HRMS v16, Frappe CRM 16.3.0, Vue 3.

**Spec:** `docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md` §2 (#30–#32), §3 E3, §4.7 (design and rulings R38–R52). Verified against `apps/crm` 16.3.0 (2026-11-29):
- `CRM Lead.status` → CRM Lead Status, `CRM Deal.status` → CRM Deal Status (records with `position`, `type`).
- `status_change_log` (CRM Status Change Log: `from`, `to`, `from_date`, `to_date`, `log_owner`) appended in `validate` by `add_status_change_log`.
- `convert_to_deal`: `create_deal` (hand-built, `CRM Deal.lead`), then `mark_converted` → `db_set("status", "Qualified")` without a log row.
- ERPNext CRM Settings (same site) creates Data field `Quotation.crm_deal`; neither CRM DocType has `company`; neither is submittable.

## Global Constraints

- Branch `feat/process-intel`; plain commits, NO Co-Authored-By / session trailers; stage explicit paths; no push.
- intel.localhost only; tests use `_Test Intel Co` helpers and never commit; demo data only for Demo Trading Co / Demo Retail Co.
- Node ids per Plan 6 (`DocType·value`); R18 matching (from node, to node, kind) unchanged.
- P2P / O2C / MFG / INV / HTP / EXP behaviour, node ids, signed-pack content hashes and governance numbers must not change: after each backend task `run_extraction()`, `run_mining(full=True)`, `verify()` → ok True, P2P 240/108, O2C 330/72, MFG 160/3, INV 248/30, HTP 38/8, EXP 120/10 (cases / exceptions).
- Every E3 code path is entered only for a member row flagged `status_flow` or a DocType listed in `nodes.COMPANY_OWNER_FIELDS`; plain documents take the existing code unchanged.
- CRM demo quotations never become Sales Orders (O2C numbers unchanged).

## Review Focus

1. **Lead converted by CRM** (`mark_converted` sets Qualified with `db_set`, no log row) → the walk ends with an unlogged move to Qualified, path-checked, not role-checked, case note. T1 `test_unlogged_final_move`.
2. **Deal that jumps Qualification → Won** → one Path exception on the deal naming the undesigned move; the designed moves of the same deal raise nothing. T1 `test_skipped_stages_path_exception`.
3. **Link from a status document** (Lead → Deal, Deal → Quotation) → from node = the source's status when the target was created, to node = the target's entry status. T1 `test_link_nodes_at_conversion`.
4. **Existing cycles untouched** (no `status_flow` row) → P2P graph node/edge ids and a P2P design's content hash identical; Quotation in DEAL claims nothing on a site without `crm_deal`. T1 `test_plain_cycles_unchanged`, T2 `test_quotation_without_crm_deal_field`.
5. **CRM case company** (no company field) → the owner's default company, else the site default; a single-company run and the pack in force use it. T1 `test_crm_case_company_from_owner`.

---

### Task 1: E3 engine — status nodes, Status Change kind, walks, cases, checks, company

**Files:** Create `flowlane/intel/status.py`, `flowlane/intel/catalog/seed/status_logs.json`, test `flowlane/intel/test_status.py`; Modify `flowlane/flowlane_intel/doctype/intel_cycle_member/intel_cycle_member.json` (+ `status_flow` Check), `intel_transition.json` (kind + `Status Change`), `intel_role_matrix_row.json` (action + `Status Change`), `flowlane/intel/nodes.py`, `extract/runner.py`, `graph/cycle_graph.py`, `govern/cases.py`, `govern/checks.py`, `govern/stats.py`, `design/generate.py` (role rows); extend `govern/test_cases.py` / `govern/test_checks.py` only if a shared helper is needed.

**Interfaces:**
- `status.spec(doctype) -> dict | None` (spec row whose DocType and log table exist); `status.statuses(doctype) -> list[dict(name, position, type)]` in position order; `status.walks(doctype, names) -> {name: [Visit(status, ts, user, logged)]}`; `status.moves(visits) -> [(prev, next)]`; `status.at(visits, ts) -> status`.
- `NodeIndex`: status rows' values from `status.statuses`; `member_nodes()` entries gain `status: {position, type}`, `is_start`/`is_end` from type; `status_doctypes()`; module `discriminator_fields()` unchanged (status rows have no listed values).
- `nodes.edge_pairs`: kind `Status Change` unnamed → position ladder.
- Extractor: one `Status Change` transition per spec'd member DocType (`method = statuslog:<log table>`).
- `cases.Graph`: `walks` for the cycle's status-flow documents; `link_nodes(a, b)`; `used()` adds moves and status entries; `company_of(doctype, row)`; CaseCtx gains `moves` (`[(doctype, name, from node, to node, ts, user, logged)]`) and the span includes visit times.
- `checks.check_roles`: logged moves as action `Status Change`; unlogged moves noted.
- `stats`: status edge stats (time in from-status), visit node stats; null-company links count for `COMPANY_OWNER_FIELDS` DocTypes.
- `design.generate._suggest_role_rows`: `Status Change` rows (write-permission roles) for status-flow DocTypes only.

- [ ] Failing tests in `test_status.py` (fixture: a throw-away test cycle `_TSTAT` on CRM Deal / CRM Lead with `_Test Intel Co`-owned documents, rolled back): `test_status_nodes_from_records`, `test_walk_from_log`, `test_unlogged_final_move`, `test_link_nodes_at_conversion`, `test_skipped_stages_path_exception`, `test_status_move_role_lane`, `test_back_move_is_edge`, `test_crm_case_company_from_owner`, `test_plain_cycles_unchanged` → implement → migrate → re-extract → pass; full suite; mining/verify unchanged → commit `feat(intel): status-based cycle engine (E3)`.

### Task 2: CRM catalogue — LEAD and DEAL cycles, link specs, variants

**Files:** `catalog/seed/cycles.json` (+ LEAD, DEAL), `seed/link_specs.json` (+ Header Link `CRM Deal.lead`, `Quotation.crm_deal`), `seed/variants_lead.json`, `seed/variants_deal.json`, `nodes.py` (`MEMBER_FILTERS[("DEAL", "Quotation")]`), `govern/cases.py` (filter on a missing field claims nothing); tests `catalog/test_crm_catalog.py`, `catalog/test_seed.py` (cycle count 6 → 8).

- LEAD: CRM Lead (status flow, Sales, start; anchor), CRM Deal (Sales, end). DEAL: CRM Lead (Sales, start), CRM Deal (status flow, Sales, start; anchor), Quotation (Sales, end). Both `required_app = crm`.
- Variants per roadmap §4.7.5 (LEAD 5, DEAL 6, one default each). No setting gates (ruling).
- [ ] tests (`test_crm_cycles_seeded`, `test_lead_variants_seeded`, `test_deal_variants_seeded`, `test_crm_graph_edges` (status ladder of the default variants, Lead·Qualified → CRM Deal, Deal·Won → Quotation, no CRM Code edge for Lead → Deal), `test_quotation_without_crm_deal_field`, `test_crm_cycles_without_app`) → implement → migrate → re-extract → pass → screenshots `/flowlane/intel/cycle/LEAD`, `/DEAL` → commit `feat(intel): lead and deal cycle catalogue`.

### Task 3: UI — status nodes in explorer, designer, pack and governance

**Files:** `frontend/src/intel/diagram/layoutCycle.js` (+ state-machine layout), `layoutCycle.test.js`, `frontend/src/intel/diagram/CycleDiagram.vue` (status type tint: Won green, Lost red), `frontend/src/intel/pages/IntelHome.vue` (LEAD / DEAL cards), `flowlane/intel/api/pack.py` + `api/design.py` (node `status` for snapshot / design graphs), `flowlane/intel/api/govern.py` (`get_documents` for a Status Change edge from walks); tests `api/test_govern.py` (+ `test_documents_status_edge`), vitest.

- Layout: nodes with `status` sit in one row per DocType in position order; Won / Lost types share the last column; plain nodes before / after the status block keep ELK order. P2P layout byte-identical (vitest `is deterministic` + fixture snapshot unchanged).
- [ ] tests (`lays status nodes in position order`, `stacks terminal statuses in one column`, `leaves graphs without status nodes unchanged`, `test_documents_status_edge`) → implement → vitest + build → screenshots → commit `feat(intel): status nodes in explorer, designer, pack and governance`.

### Task 4: Demo data, designs, packs, verify

**Files:** `flowlane/intel/demo/{chains_crm.py, generate_crm.py, generate.py, masters.py, verify.py}`; test `demo/test_generate_small.py` (+ CRM small N).

- Setup: ERPNext CRM integration fields (`Quotation.crm_deal`), user Rhea (Sales User, Sales lane, default company Demo Retail Co), Demo CRM Customer.
- Per company over Jun–Nov 2026: ~80 leads (Trading: 50 % standard → converted, 10 % nurture → converted, 25 % disqualified, 15 % open; Retail similar plus 4 converted before qualifying) and ~50 deals (≈ 40 from leads + 10 direct): 50 % won, 30 % lost, 20 % open; back-dated status change logs. Planted: Trading 4 deals jumping to Won from Qualification / Demo/Making (Path), 3 deals with stage moves by Meena (Role); Retail 4 leads converted before qualifying (Path; not designed there), 2 re-opened lost deals (Path). Won deals → Quotation (submitted, `crm_deal` set) for ~60 % of them; no Sales Orders.
- Designs + signed packs per company (Trading LEAD: Standard qualification, Nurture, Disqualify, Convert before qualifying; Trading DEAL: Standard pipeline, Direct deal, Lost with reason, Deal fast-track; Retail LEAD: Standard qualification, Nurture, Disqualify; Retail DEAL: Standard pipeline, Direct deal, Lost with reason — re-opens are planted as Path exceptions there); ground truth by names (cases, exceptions per type per cycle, quotation hand-offs, median days in Proposal); `run(cycles=("LEAD","DEAL"))` leaves other cycles alone.
- [ ] small-N test → generate → run_mining(full) → verify ok for all eight cycles (paste) → screenshots explorer/design/pack/govern for LEAD and DEAL → commit `feat(intel): lead and deal demo data`.

### Task 5: Docs

- `flowlane/intel/README.md`: cycles incl. LEAD / DEAL, status-based cycles (E3) section, CRM link specs, company rule; roadmap §2 statuses ✅ for #30–#32, §4.7 as-built notes and backlog.
- [ ] commit `docs(intel): lead and deal cycles`.
