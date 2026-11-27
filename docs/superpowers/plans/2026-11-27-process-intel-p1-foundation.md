# Process Intel — Plan 1: Foundation (extractor, catalogue, variant explorer) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a new demo site, clicking Procure-to-Pay at `/flowlane/intel/cycle/P2P` shows every standard ERPNext P2P path — extracted from the site's real code and config — as a swimlane map with gates, loops and custom-rule markers, plus a per-DocType lifecycle page.

**Architecture:** New Frappe module `Flowlane Intel` inside the `flowlane` app. Pure Python logic in `flowlane/intel/` (AST extraction, graph building) with DocTypes in `flowlane/flowlane_intel/doctype/`. Whitelisted APIs in `flowlane/intel/api/`. New Vue pages under `frontend/src/intel/` with a new elkjs-based layout function and SVG renderer; Flowlane's existing pages, store and swimlane engine are untouched.

**Tech Stack:** Frappe/ERPNext v16, Python `ast`, Vue 3 + frappe-ui 1.0.0-beta.19, vue-router 4, elkjs (new dependency), vitest.

**Spec:** `docs/superpowers/specs/2026-11-27-process-intel-design.md` (approved). This plan covers spec phases **P0 + P1**. Plans 2–5 (Designer, Sign-off, Governance, O2C + landscape) are written after this one lands, because P0/P1 outcomes (real edge list, elkjs fit) shape them.

## Global Constraints

- Work on branch `feat/process-intel` off `version-16` in `apps/flowlane`. Never commit to `version-16` directly.
- Commit messages: plain conventional commits. **No `Co-Authored-By` or session trailers** (user rule).
- All Intel DocTypes: module `Flowlane Intel`, names prefixed `Intel `.
- Develop and test only on site `intel.localhost` (bench `onebook-bench`). Never run tests or migrations against `onebook.localhost`.
- Do not modify existing Flowlane pages, router entries, store, or `frontend/src/diagram/*`. Add new files; the only shared-file edits allowed are `router.js` (append routes), `hooks.py`, `modules.txt`, `setup.py` (append calls), `package.json` (add elkjs).
- `Intel Settings.enable_event_capture` defaults to `0`.
- Plain-language fallback: when no Intel Phrase matches, show the raw condition — never invent wording.
- Backend tests: `cd /workspace/development/onebook-bench && bench --site intel.localhost run-tests --app flowlane --module <dotted.module>`.
- Frontend tests/build: `cd /workspace/development/onebook-bench/apps/flowlane/frontend && yarn test && yarn build`.

## Review Focus

1. **Mapper dict passed through a local variable** (`fields = {...}; get_mapped_doc("Purchase Order", name, fields, ...)`, also `mapper = {...}` in `make_delivery_note`) → must resolve to a real transition, not be dropped. Pinned in Task 2 (`test_resolves_mapping_dict_from_local_variable`) and Task 4 (PO → PI and SO → DN asserted on real ERPNext).
2. **Re-running the extractor** (twice, or after a mapper disappears) → no duplicate transitions; vanished ones become `active = 0`, never deleted. Pinned in Task 4 (`test_rerun_is_idempotent`, `test_missing_transition_deactivated`).
3. **A cycle member DocType missing on the site** (e.g. app not installed) → explorer still renders, member skipped with a note. Pinned in Task 6 (`test_missing_member_doctype_is_skipped`).
4. **DocPerm with no submit role, or several** → deterministic lane: submit role first, else create role, ties broken by `default_lane_hint`, then alphabetical. Pinned in Task 6 (`test_lane_resolution_order`).
5. **Workflow transition with a complex Python condition** → shown raw and flagged `machine_checkable = False`; simple `doc.field op value` parsed. Pinned in Task 6 (`test_workflow_condition_parsing`).

---

### Task 1: Demo site, module, roles, Intel Settings

**Files:**
- Modify: `flowlane/modules.txt` (append `Flowlane Intel`)
- Create: `flowlane/flowlane_intel/__init__.py`, `flowlane/flowlane_intel/doctype/__init__.py`
- Create: `flowlane/flowlane_intel/doctype/intel_settings/` (Single; json + py)
- Create: `flowlane/intel/__init__.py`, `flowlane/intel/setup.py`
- Modify: `flowlane/setup.py` — `ensure_setup()` additionally calls `flowlane.intel.setup.ensure_intel_setup()`
- Test: `flowlane/intel/test_setup.py`

**Interfaces:**
- Produces: `flowlane.intel.setup.ensure_intel_setup() -> None` (idempotent; creates roles `Intel Consultant`, `Intel Approver`, `Process Analyst`, `Lane Manager`; later tasks append catalogue seeding to it). Intel Settings fields: `enable_event_capture` (Check, default 0), `mining_schedule` (Select: Nightly/Hourly/Manual, default Nightly), `visibility_mode` (Select: Analyst-all/Lane-masked, default Analyst-all).

- [ ] **Step 1: Create site** — `cd /workspace/development/onebook-bench && bench new-site intel.localhost --admin-password 'Intel#Test123' --install-app erpnext --install-app flowlane && bench --site intel.localhost set-config allow_tests true`. Complete ERPNext setup wizard non-interactively (company "Demo Trading Co", INR, India) via `bench --site intel.localhost execute frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs '{...}'` or the UI. Expected: `bench --site intel.localhost list-apps` shows frappe, erpnext, flowlane.
- [ ] **Step 2: Write failing tests** `test_roles_created` (all 4 roles exist after `ensure_intel_setup()`), `test_idempotent` (second call raises nothing, role count unchanged), `test_capture_off_by_default` (`frappe.get_single("Intel Settings").enable_event_capture == 0`).
- [ ] **Step 3: Run** `bench --site intel.localhost run-tests --app flowlane --module flowlane.intel.test_setup` → FAIL (module/doctype missing).
- [ ] **Step 4: Implement** module, Intel Settings DocType (permissions: System Manager, Intel Consultant read/write), `ensure_intel_setup()`, hook call; `bench --site intel.localhost migrate`.
- [ ] **Step 5: Run tests** → PASS.
- [ ] **Step 6: Commit** `feat(intel): add Flowlane Intel module, roles and settings`.

### Task 2: Pure AST mapper scanner

**Files:**
- Create: `flowlane/intel/extract/__init__.py`, `flowlane/intel/extract/mappers.py`
- Test: `flowlane/intel/extract/test_mappers.py` (plain `unittest.TestCase`, no DB)

**Interfaces:**
- Produces:
  - `@dataclass MapperHit: from_doctype: str|None, to_doctype: str|None, method: str, link_child_doctype: str|None, link_field: str|None, requires_submitted: bool, partial_allowed: bool, condition_text: str, is_dynamic: bool, source_file: str, source_line: int`
  - `scan_source(source: str, module_path: str, source_file: str) -> list[MapperHit]` — `module_path` like `erpnext.buying.doctype.purchase_order.purchase_order`; `method` = `module_path + "." + enclosing top-level function name`.
  - `scan_app(app: str, app_root: str) -> list[MapperHit]` — walks `*.py` under the app's package dir, skips files that fail to parse, skips `test_*.py`.

- [ ] **Step 1: Write failing tests** using inline source strings:
  - `test_literal_mapping` — PO → PR excerpt (copy of `make_purchase_receipt`'s `get_mapped_doc` call): one hit, from `Purchase Order`, to `Purchase Receipt`, `link_child_doctype == "Purchase Receipt Item"`, `link_field == "purchase_order"`, `requires_submitted is True`, `partial_allowed is True` (item `condition` mentions `qty`), `method.endswith(".make_purchase_receipt")`.
  - `test_resolves_mapping_dict_from_local_variable` — `fields = {"Purchase Order": {"doctype": "Purchase Invoice", ...}, "Purchase Order Item": {"doctype": "Purchase Invoice Item", "field_map": {"parent": "purchase_order"}}}` then `doc = get_mapped_doc("Purchase Order", source_name, fields, target_doc)` → hit PO → PI, `link_field == "purchase_order"`.
  - `test_dynamic_source_flagged` — first arg is a variable → one hit, `is_dynamic is True`, `from_doctype is None`.
  - `test_nested_function_reports_outer_method` — call inside a nested `def` reports the top-level function.
  - `test_no_parent_map_gives_no_link_field` — header-only mapping → `link_field is None`.
- [ ] **Step 2: Run** `... --module flowlane.intel.extract.test_mappers` → FAIL (import error).
- [ ] **Step 3: Implement.** Detect calls whose func is `Name("get_mapped_doc")` or `Attribute(attr="get_mapped_doc")`. Resolve arg 3: if `ast.Dict` use it; if `ast.Name`, use the last `Assign` to that name *before the call* within the same enclosing function whose value is an `ast.Dict`; otherwise `is_dynamic=True`. Literal-evaluate keys/values with `ast.literal_eval` where possible; non-literal values (lambdas) are ignored except `condition` → `condition_text = ast.unparse(node)`, `partial_allowed = "qty" in condition_text`. `requires_submitted` = source entry's `validation` dict has `docstatus` with `["=", 1]`.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** `feat(intel): AST scanner for get_mapped_doc transitions`.

### Task 3: Catalogue DocTypes and seed loader

**Files:**
- Create DocTypes under `flowlane/flowlane_intel/doctype/`: `intel_cycle` (+ child `intel_cycle_member`), `intel_link_spec`, `intel_setting_gate`, `intel_phrase`
- Create: `flowlane/intel/catalog/__init__.py`, `flowlane/intel/catalog/seed.py`, `flowlane/intel/catalog/seed/cycles.json`, `link_specs.json`, `setting_gates.json`, `phrases.json`
- Modify: `flowlane/intel/setup.py` — `ensure_intel_setup()` calls `ensure_catalog()`
- Test: `flowlane/intel/catalog/test_seed.py`

**Interfaces:**
- Produces:
  - Intel Cycle: name = `cycle_name` (`P2P`, `O2C`), `title`, `anchor_doctype`; child Intel Cycle Member: `member_doctype` (Link DocType), `default_lane_hint` (Data), `is_start` (Check), `is_end` (Check).
  - Intel Link Spec: `child_doctype`, `doctype_field`, `name_field`, `kind` (Select: Payment Reference/Return/Amend/Journal Reference), `cycle`.
  - Intel Setting Gate: `settings_doctype`, `fieldname`, `value`, `effect` (Opens/Blocks), `from_doctype`, `to_doctype`, `plain_label`.
  - Intel Phrase: `pattern`, `is_regex` (Check), `plain_text`.
  - `flowlane.intel.catalog.seed.ensure_catalog() -> dict` (counts upserted per DocType; upsert by natural key, never duplicates, never overwrites a row with `custom = 1`).
- Seed content (exact):
  - P2P members (doctype → lane hint): Material Request → Stores (start), Request for Quotation → Purchase, Supplier Quotation → Purchase, Purchase Order → Purchase (start), Purchase Receipt → Stores, Purchase Invoice → Accounts, Payment Entry → Accounts (end), Sales Order → Sales (start, cross-cycle). Anchor: Purchase Order.
  - O2C members: Lead, Opportunity → Sales; Quotation → Sales (start); Sales Order → Sales (start); Delivery Note → Warehouse; Sales Invoice → Accounts; Payment Entry → Accounts (end). Anchor: Sales Order.
  - Link specs: Payment Entry Reference (`reference_doctype`/`reference_name`, Payment Reference, both cycles); `return_against` on Purchase Receipt, Purchase Invoice, Delivery Note, Sales Invoice (Return); `amended_from` (Amend, every member).
  - Setting gates: `Buying Settings.po_required = No` Opens `__new__ → Purchase Invoice`; `Buying Settings.pr_required = No` Opens `Purchase Order → Purchase Invoice`; `Selling Settings.so_required = No` Opens `__new__ → Delivery Note` and `Quotation → Sales Invoice`; `Selling Settings.dn_required = No` Opens `Sales Order → Sales Invoice`. (Check field option values in the Settings JSON — `po_required`/`pr_required`/`so_required`/`dn_required` exist in v16.)
  - Phrases: `per_received < 100` → "not fully received"; `per_received >= 100` → "fully received"; `per_billed < 100` → "not fully billed"; `per_billed == 100` → "fully billed"; `per_delivered < 100` → "not fully delivered"; `docstatus == 1` → "submitted"; `docstatus == 2` → "cancelled"; `status == 'Closed'` → "closed by hand"; `status == 'On Hold'` → "on hold".

- [ ] **Step 1: Write failing tests** `test_seed_counts` (2 cycles; P2P has 8 members; ≥ 6 link specs; 5 setting gates; ≥ 9 phrases), `test_seed_idempotent` (second run → same counts), `test_custom_row_not_overwritten` (edit a phrase, set `custom=1`, reseed, text unchanged).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** DocTypes (permissions: System Manager, Intel Consultant full; others read), JSON seeds, `ensure_catalog()`. Add a `custom` Check to Intel Phrase and Intel Setting Gate.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(intel): catalogue doctypes and seed data`.

### Task 4: Transitions, extractor runs, runner

**Files:**
- Create DocTypes: `intel_transition`, `intel_extractor_run`
- Create: `flowlane/intel/extract/runner.py`, `flowlane/intel/extract/dashboards.py`
- Create: `flowlane/intel/api/__init__.py`, `flowlane/intel/api/extract.py`
- Test: `flowlane/intel/extract/test_runner.py` (IntegrationTestCase, real ERPNext code)

**Interfaces:**
- Consumes: `scan_app` (Task 2); Intel Cycle / Link Spec (Task 3).
- Produces:
  - Intel Transition (name = `fingerprint`): `from_doctype` (Data; `__new__` allowed), `to_doctype` (Data), `kind` (Select: Mapper/Dashboard/Link Field/Payment Reference/Return/Amend/Manual), `method`, `app`, `source_file`, `source_line`, `link_child_doctype`, `link_field`, `requires_submitted`, `partial_allowed`, `condition_text`, `is_dynamic`, `active`, `last_run`.
  - Intel Extractor Run: `started_on`, `finished_on`, `status` (Running/Done/Failed), `apps_scanned` (JSON), `counts` (JSON), `diff_summary` (JSON `{added:[], removed:[], changed:[]}` of fingerprints), `error`.
  - `fingerprint(from_doctype: str, to_doctype: str, kind: str, method: str) -> str` = sha1 hex of `"|".join(...)`.
  - `run_extraction() -> str` (Run name). Dynamic hits are stored with `fingerprint("?", "?", "Mapper", method + ":" + str(line))`, `is_dynamic = 1`.
  - `scan_dashboards(doctypes: list[str]) -> list[tuple[str, str, str]]` → `(from, to, fieldname)`.
  - `@frappe.whitelist() flowlane.intel.api.extract.rescan() -> str` (enqueues `run_extraction`, Intel Consultant/System Manager only) and `get_last_run() -> dict`.

- [ ] **Step 1: Write failing tests:**
  - `test_known_p2p_o2c_transitions_found` — after `run_extraction()`, active Mapper transitions exist for each pair: (Material Request, Purchase Order), (Material Request, Supplier Quotation), (Material Request, Request for Quotation), (Supplier Quotation, Purchase Order), (Sales Order, Purchase Order), (Sales Order, Material Request), (Purchase Order, Purchase Receipt), (Purchase Order, Purchase Invoice), (Purchase Receipt, Purchase Invoice), (Quotation, Sales Order), (Sales Order, Delivery Note), (Sales Order, Sales Invoice), (Delivery Note, Sales Invoice).
  - `test_po_to_pr_link_field` — PO → PR has `link_child_doctype == "Purchase Receipt Item"`, `link_field == "purchase_order"`, `requires_submitted == 1`.
  - `test_new_without_source_added` — `__new__ → Purchase Order` and `__new__ → Purchase Invoice` exist with kind Manual.
  - `test_link_spec_transitions` — `Purchase Order → Payment Entry` and `Purchase Invoice → Payment Entry` exist with kind Payment Reference.
  - `test_rerun_is_idempotent` — two runs → same active count; second run `diff_summary.added == []`.
  - `test_missing_transition_deactivated` — insert a fake Mapper transition, run → it has `active == 0` and appears in `diff_summary.removed`; it still exists.
- [ ] **Step 2: Run** `... --module flowlane.intel.extract.test_runner` → FAIL.
- [ ] **Step 3: Implement** `run_extraction()`: create Run (Running) → `scan_app` for each `frappe.get_installed_apps()` via `frappe.get_app_path(app)` → upsert by fingerprint → dashboards for union of cycle members (via `frappe.get_meta(dt).get_dashboard_data()`, kind Dashboard, skip if a Mapper with same from/to exists) → `__new__ → member` (kind Manual) for every member not `istable` and not `issingle` → for each Payment Reference link spec, `member → Payment Entry` for members in the same cycle that are `is_submittable`; Return/Amend specs → self-transitions `X → X` of that kind → deactivate fingerprints not seen this run → write counts/diff → Done. Any exception → Run Failed with traceback in `error`, re-raise. Also make `ensure_intel_setup()` enqueue `run_extraction` (queue `long`, `enqueue_after_commit=True`) so every `bench migrate` refreshes transitions (spec §7.1).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Checkpoint for user (spec P0 exit).** `bench --site intel.localhost execute flowlane.intel.extract.runner.print_cycle_edges --kwargs '{"cycle":"P2P"}'` (add this helper: prints `from → to  kind  link_child.link_field  method`) and paste the output to the user for review before continuing.
- [ ] **Step 6: Commit** `feat(intel): extractor runner with transitions and run history`.

### Task 5: Variants for P2P

**Files:**
- Create DocTypes: `intel_variant` (+ child `intel_variant_step`)
- Create: `flowlane/intel/catalog/variants.py`, `flowlane/intel/catalog/seed/variants_p2p.json`
- Modify: `flowlane/intel/catalog/seed.py` — `ensure_catalog()` also loads variants *after* an extractor run exists (if none, call `run_extraction()` first)
- Test: `flowlane/intel/catalog/test_variants.py`

**Interfaces:**
- Consumes: Intel Transition, `fingerprint`, `run_extraction` (Task 4).
- Produces:
  - Intel Variant: `cycle`, `variant_name` (unique within cycle), `plain_description`, `is_default`, `custom`, child Intel Variant Step: `sequence`, `from_doctype`, `to_doctype`, `kind`, `transition` (Link Intel Transition, resolved).
  - `resolve_variant_steps(variant_name: str) -> list[dict]` → each step plus `available: bool` (resolved transition exists and `active`).
  - `variant_available(variant_name: str) -> bool` (all steps available).
- Seed `variants_p2p.json` (steps as from → to, kind Mapper unless noted):
  1. **Standard (default):** MR → PO; PO → PR; PR → PI; PI → PE (Payment Reference)
  2. **Quotation-led:** MR → SQ; SQ → PO
  3. **RFQ-led:** MR → RFQ; RFQ → SQ; SQ → PO
  4. **Make-to-order via MR:** SO → MR; MR → PO
  5. **Make-to-order direct:** SO → PO
  6. **Direct PO:** `__new__` → PO (Manual)
  7. **Skip receipt:** PO → PI
  8. **Direct invoice:** `__new__` → PI (Manual)
  9. **Advance payment against PO:** PO → PE (Payment Reference)
  10. **Receipt without PO:** `__new__` → PR (Manual)
  11. **Purchase return:** PR → PR (Return)
  12. **Debit note:** PI → PI (Return)
  13. **Cancel & amend:** PO → PO (Amend); PI → PI (Amend)
  (RFQ → SQ: verify the mapper pair exists in Task 4 output; if not, mark the step `kind Dashboard` and note it in the commit.)

- [ ] **Step 1: Write failing tests** `test_p2p_variants_seeded` (13 variants, exactly one `is_default`), `test_steps_resolve_to_active_transitions` (every step of variants 1, 2, 5, 6, 7, 9 has `available == True`), `test_unavailable_when_transition_inactive` (deactivate PO → PI → `variant_available("Skip receipt") is False`).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** DocTypes, seed, resolver (match by `fingerprint` for Manual/Link Spec kinds; for Mapper match any active transition with same from/to/kind regardless of method).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(intel): P2P variant catalogue`.

### Task 6: Cycle graph and lifecycle APIs

**Files:**
- Create: `flowlane/intel/graph/__init__.py`, `flowlane/intel/graph/cycle_graph.py`, `flowlane/intel/graph/site_config.py`, `flowlane/intel/graph/lifecycle.py`
- Create: `flowlane/intel/api/explorer.py`
- Test: `flowlane/intel/graph/test_cycle_graph.py`, `test_site_config.py`, `test_lifecycle.py`

**Interfaces:**
- Consumes: Tasks 3–5.
- Produces (all JSON-serialisable dicts; these shapes are the frontend contract):
  - `site_config.lane_for(doctype: str, hint: str|None) -> {"lane": str, "roles": list[str], "source": "submit"|"create"|"hint"}` — order: roles with `submit` perm (DocPerm + Custom DocPerm, permlevel 0) → roles with `create` → `hint` → `"Unassigned"`; among several roles pick the one equal to/containing the hint word, else alphabetical first; system roles `System Manager`, `Administrator`, `All`, `Guest` ignored.
  - `site_config.workflows_for(doctype) -> list[{"name", "states": [..], "transitions": [{"state","action","next_state","allowed","condition","plain": str|None, "machine_checkable": bool, "parsed": {"field","op","value"}|None}]}]` — `condition` matching `^doc\.(\w+)\s*(==|!=|>=|<=|>|<)\s*(.+)$` with a literal right side → parsed; anything else → `machine_checkable False`, `plain None`.
  - `site_config.markers_for(doctype) -> {"custom_fields": int, "property_setters": int, "server_scripts": int, "client_scripts": int, "print_formats": int, "doc_events": list[str]}`.
  - `site_config.gate_states(cycle) -> list[{"gate": name, "from", "to", "effect", "current_value", "open": bool, "plain_label"}]`.
  - `cycle_graph.build_cycle_graph(cycle: str) -> {"cycle", "lanes": [str], "nodes": [{"id": doctype|"__new__", "label", "lane", "lane_source", "markers", "workflow": {...}|None, "missing": bool}], "edges": [{"id": fingerprint, "from", "to", "kind", "variants": [names], "requires_submitted", "partial_allowed", "gate": {...}|None, "blocked": bool, "loop": "partial"|"rework"|"return"|None, "method", "source": "file:line"}], "stubs": [{"from","to"}], "variants": [{"name","is_default","available","edge_ids":[...]}], "notes": [str]}` — nodes = cycle members present on the site (+ `__new__`); members whose DocType doesn't exist → excluded and a note added; edges = active transitions with both ends in nodes; transitions leaving the cycle → `stubs`.
  - `lifecycle.build_lifecycle(doctype: str) -> {"doctype", "docstatus": [...], "workflow": {...}|None, "statuses": [{"status", "rule_raw", "rule_plain"}]}` — statuses read from `erpnext.controllers.status_updater.status_map.get(doctype, [])`; `rule_plain` = each `and`-separated clause mapped via Intel Phrase, joined with ", "; any clause without a phrase → keep raw clause.
  - `@frappe.whitelist() explorer.get_cycle_graph(cycle: str) -> dict` and `explorer.get_lifecycle(doctype: str) -> dict` — require read perm on Intel Cycle.

- [ ] **Step 1: Write failing tests:**
  - `test_lane_resolution_order` — with a test DocType perm setup (or Purchase Order on the fresh site): PO lane `source == "submit"`; a DocType with only create perms → `source == "create"`; one with neither → lane equals hint.
  - `test_workflow_condition_parsing` — create a Workflow on Purchase Order with conditions `doc.grand_total > 50000` (→ parsed `{"field":"grand_total","op":">","value":50000}`, machine_checkable True) and `frappe.session.user in get_approvers(doc)` (→ machine_checkable False).
  - `test_cycle_graph_p2p_contents` — nodes include Purchase Order, Purchase Receipt, Purchase Invoice, `__new__`; edge PO → PI has `variants` containing "Skip receipt"; edge PO → PR has `partial_allowed True`; self-edge PI → PI with kind Amend has `loop == "rework"`; `variants` list has 13 entries.
  - `test_gate_reflects_settings` — set `Buying Settings.pr_required = "Yes"` → PO → PI edge `blocked True`; set `"No"` → `blocked False`.
  - `test_missing_member_doctype_is_skipped` — add a member `Nonexistent DocType` to a test cycle → graph builds, `notes` mentions it, no node for it.
  - `test_lifecycle_purchase_order` — `statuses` contains "To Receive and Bill" with `rule_plain` containing "not fully received" and "not fully billed".
- [ ] **Step 2: Run** each module → FAIL.
- [ ] **Step 3: Implement** the four modules and API.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(intel): cycle graph, site config and lifecycle APIs`.

### Task 7: Layout function (elkjs) — spike + pure module

**Files:**
- Modify: `frontend/package.json` (add `elkjs`)
- Create: `frontend/src/intel/diagram/layoutCycle.js`, `frontend/src/intel/diagram/layoutCycle.test.js`, `frontend/src/intel/diagram/fixtures/p2pGraph.json` (captured output of `get_cycle_graph("P2P")` from Task 6)

**Interfaces:**
- Consumes: graph shape from Task 6.
- Produces: `async layoutCycle(graph, { direction = 'RIGHT', manual = {} } = {}) -> { width, height, lanes: [{ name, y, height }], nodes: [{ id, x, y, w, h, lane, shape: 'box'|'start' }], edges: [{ id, points: [{x,y}], loop: string|null, labelX, labelY }] }`. Lanes are horizontal bands in `graph.lanes` order; every node lies fully inside its lane band; `__new__` renders as `shape: 'start'`. Self-loop edges (`from === to`) are not passed to ELK; they get a fixed arc above the node (points computed locally). `manual[id] = {x, y}` overrides a node position after layout.

- [ ] **Step 1: Spike (throwaway, not committed).** Render the fixture with elkjs `layered` + `elk.partitioning.activate` (partition = lane index) in a scratch HTML page; confirm lanes, a diamond-ready node size and edge routing are acceptable. Report a screenshot/description to the user; if partitioning can't keep lanes clean, fall back to: ELK for x-order only, y from lane band — and note the choice in the commit.
- [ ] **Step 2: Write failing tests** (vitest, node env): `nodes inside their lane band`, `lanes follow graph.lanes order`, `self loops excluded from ELK and drawn above node` (loop edge points all have y < node.y), `manual override wins`, `deterministic` (two runs → identical output), `__new__ is a start shape`.
- [ ] **Step 3: Run** `yarn test layoutCycle` → FAIL.
- [ ] **Step 4: Implement** `layoutCycle`.
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `feat(intel): elkjs-based cycle layout`.

### Task 8: Explorer and lifecycle pages

**Files:**
- Modify: `frontend/src/router.js` (append routes only)
- Create: `frontend/src/intel/pages/IntelHome.vue`, `CycleExplorer.vue`, `DoctypeLifecycle.vue`
- Create: `frontend/src/intel/data/explorer.js` (frappe-ui resources for `get_cycle_graph`, `get_lifecycle`, `rescan`, `get_last_run`)
- Create: `frontend/src/intel/diagram/CycleDiagram.vue`, `frontend/src/intel/diagram/edgeStyle.js`, `frontend/src/intel/diagram/edgeStyle.test.js`
- Create: `frontend/src/intel/components/VariantList.vue`, `FilterChips.vue`, `NodeDetailPanel.vue`

**Interfaces:**
- Consumes: Task 6 APIs, Task 7 `layoutCycle`.
- Produces: routes `/intel` (name `IntelHome`), `/intel/cycle/:cycle` (`IntelCycle`), `/intel/doctype/:doctype` (`IntelDoctype`); `edgeStyle(edge, { highlightedVariant, filters }) -> { stroke, width, dash, opacity, visible }`:
  - kind Mapper/Dashboard/Payment Reference: stroke `#475569`, solid; Manual (`__new__`): dashed `6 6`; edge with `gate.effect === 'Opens'`: stroke `#b45309`, dashed; `blocked`: stroke `#a3a3a3`, opacity 0.5, visible only if `filters.blocked`; `loop`: stroke `#6b46c1`, dashed `4 4`, visible only if `filters.loops`; highlighted variant: width 3, others opacity 0.25.

- [ ] **Step 1: Write failing `edgeStyle` tests** for each rule above (blocked hidden by default; loop hidden when `filters.loops === false`; highlight dims non-members).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** `edgeStyle.js`. **Step 4: Run** → PASS.
- [ ] **Step 5: Build pages.** IntelHome: list cycles (P2P, O2C) with last extractor run time and a "Re-scan" button (Intel Consultant only). CycleExplorer: toolbar filter chips (Gates ✓, Loops ✓, Custom rules ✓, Blocked paths, default as listed), diagram (SVG from `layoutCycle` + `edgeStyle`; nodes show label, ⚑ when any marker count > 0, workflow diamond badge when a workflow exists), VariantList on the right (hover → `highlightedVariant`; unavailable variants greyed with "not available on this version"), NodeDetailPanel on node click (lane + source roles, markers, workflow transitions with `plain` or raw + "not machine-checkable" tag, link to `/intel/doctype/:doctype`), `notes` shown as a dismissible banner. DoctypeLifecycle: docstatus chain, workflow states, status table (status · raw rule · plain rule).
- [ ] **Step 6: Verify** `yarn test && yarn build` green; then `bench --site intel.localhost serve`-equivalent (bench already running on 8001; open `http://intel.localhost:8001/flowlane/intel/cycle/P2P` with Host header) and confirm with the headless Playwright setup noted in project memory: page renders, 13 variants listed, hovering "Skip receipt" highlights PO → PI, clicking Purchase Order opens the panel. Save a screenshot to the scratchpad and show the user.
- [ ] **Step 7: Commit** `feat(intel): cycle explorer and lifecycle pages`.

---

## Later plans (outline only — written after Plan 1 lands)

- **Plan 2 — Designer (spec P2):** Flowlane field extensions + patch; read-only guard in `save_steps`; hierarchy auto-create; generate To-Be from variants; Gap / Rule / Role Matrix / Scope; differences-only view; regenerate-diff + merge rule; company clone.
- **Plan 3 — Sign-off (spec P3):** Signed Pack snapshot / hash / lane hashes; signatories; approve + carry-forward; version diff; PDF.
- **Plan 4 — Governance (spec P4):** demo generator (two companies, planted paths / role violations / approval bypasses, ground truth); capture hook; backfill; links; cases; path / role / approval checks; exceptions; stats; Actual / Compare; audit pack.
- **Plan 5 — O2C + landscape (spec P5):** O2C variants; landscape page; polish.
