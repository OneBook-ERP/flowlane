# Process Intel — Plan 10: Step cards (consultant view)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every step of a cycle map opens a **step card**: who acts, fields to fill, rules that block, buttons to the next step, notifications and assignments, print, and every customisation, each item tagged Standard / Configured / Custom with its source. Signed packs made from now on freeze the cards of their steps.

**Architecture:** New package `flowlane/intel/stepcard/`: pure scanners (DocType JSON diff, Python AST rules, JS via acorn in a node subprocess), DB readers, one assembler with a Redis cache keyed by a config stamp. No new DocType, no extractor work. Snapshot schema 2 adds frozen cards; stored snapshots are never rebuilt.

**Tech Stack:** Frappe/ERPNext/HRMS/CRM v16, Python `ast`, node 24 + acorn 8 (frontend `node_modules`), Vue 3, vitest.

**Spec:** `docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md` §4.8 (rulings R55–R65). Verified on intel.localhost (2026-12-06): no Python JS parser in the bench env; acorn 8.17 in `frontend/node_modules`, 7.4 in `apps/frappe/node_modules`; Server Scripts disabled on the bench; 360 Custom Fields (PO: `workflow_state` user-made, regional / dimension fields system-generated with no module); PO default print format set by a system-generated Property Setter; ERPNext PO JS buttons call `me.make_purchase_receipt()` whose body calls `frappe.model.open_mapped_doc({method: "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt"})`.

## Global Constraints

- Branch `feat/process-intel`; plain commits, NO Co-Authored-By / session trailers; stage explicit paths; no push.
- intel.localhost only; tests never commit (except DDL-bearing fixtures, which clean up explicitly).
- Code is parsed, never imported or executed: Python with `ast`, JavaScript with acorn (`js_scan.cjs` is our scanner; the scanned JS is data).
- Governance is on hold: no change to mining, cases, checks or stats. After each backend task `run_extraction()`, `run_mining(full=True)`, `verify()` → ok True, P2P 240/108, O2C 330/72, MFG 160/3, INV 248/30, HTP 38/8, EXP 120/10, LEAD 160/4, DEAL 100/9.
- Extraction time recorded before / after (no card work in the extractor; today ≈ 7–11 s).
- Existing signed packs' `content_hash` never changes; snapshots without `step_cards` hash and slice exactly as before.
- Demo customisations only on Purchase Order (already Configured by its workflow), user-made, inert for existing documents and tests.

## Review Focus

1. **Property Setter reqd 0 → 1** on a standard field → the field item shows the change `reqd: 0 → 1` read from the DocType JSON on disk, tagged Configured with the Property Setter name; a system-generated setter on the same DocType is Standard. T1 `test_property_setter_change_from_disk`.
2. **Throw conditions and the class chain** → a throw in an `else` reads `not (<if test>)`, `_("…")` is unwrapped, a base method the subclass extends with `super()` keeps its rules, one redefined without `super()` loses them, bases from another app are not followed. T2 `test_throw_condition_and_inheritance`.
3. **Button to next step** → `add_custom_button(__("Purchase Receipt"), () => { me.make_purchase_receipt(); }, __("Create"))` resolves through the same-file method to the mapper method and links the PO → PR Mapper transition; a source with a syntax error is reported alone and the other sources still scan. T3 `test_button_method_resolved_through_method`, `test_syntax_error_isolated`.
4. **Signed packs unchanged** → every stored pack's snapshot re-hashes to its `content_hash`; a schema-1 snapshot gives the same lane slices as before; a new snapshot carries `schema: 2` and frozen cards without timestamps. T4 `test_existing_pack_hashes_unchanged`, `test_new_snapshot_has_frozen_cards`.
5. **Low noise** → with *Show standard* off a section shows only Configured / Custom items and mandatory fields, counts the hidden standard ones, and hides `scope: other` items of a sub-type node. T5 vitest `hides standard items unless mandatory`.

---

### Task 1: Field diff, origins and DB configuration

**Files:** Create `flowlane/intel/stepcard/{__init__.py, origin.py, fields.py, config.py}`, tests `stepcard/test_fields.py`, `stepcard/test_config.py`.

**Interfaces:**
- `origin.tag_for_app(app) -> "Standard" | "Custom"`; `origin.record_origin(row) -> tag` (user-made → Configured; system-generated → app of its module, else Standard); `origin.file_source(path, line) / record_source(doctype, name, modified)`.
- `fields.standard_json(doctype) -> dict | None` (owning app's JSON on disk); `fields.field_items(doctype) -> list[dict]` (site meta fields + child tables' fields, each with origin, source, fill flags, `changes: [{property, from, to, origin, source}]`); `fields.doctype_changes(doctype)` (DocType-level Property Setters).
- `config.perms(doctype)`, `notifications(doctype)`, `assignment_rules(doctype)`, `auto_repeat(doctype)`, `naming(doctype)`, `print_formats(doctype)`, `user_permission_fields(doctype)`, `webhooks(doctype)`, `dimensions(doctype)`; each returns a list of items with `origin` / `source`.
- [ ] Failing tests: `test_standard_json_read_from_disk`, `test_property_setter_change_from_disk`, `test_custom_field_user_made_is_configured`, `test_system_generated_field_is_standard`, `test_child_table_fields_grouped`, `test_notification_recipients`, `test_webhook_host_only`, `test_user_permission_fields`, `test_naming_series_options` → implement → pass → full suite → verify unchanged → commit `feat(intel): step card fields and site configuration`.

### Task 2: Python rules — controllers, hooks, Server Scripts

**Files:** Create `flowlane/intel/stepcard/pyrules.py`, test `stepcard/test_pyrules.py`; reuse `extract/handbuilt.py` (`parse`, `scan_function_tree`) and `extract/hooks.py` (`handler_targets`, `doctype_overrides`, `_module_file`).

**Interfaces:**
- Pure: `rules_in_class(tree, class_name, source_file) -> list[Rule]`, `rules_in_function(tree, function, source_file)`, `Rule(method, condition, message, plain, line, kind)`; `class_bases(tree, class_name) -> [(module, class)]` from the module's imports.
- Site: `controller_rules(doctype) -> list[item]` (controller or override class + same-app bases, shadowing rule R57); `hook_rules(doctype)` (doc_events handlers, event = hook key); `server_script_items(doctype) -> (rules, created, notes)` (DocType Event scripts by `reference_doctype`, API scripts naming the DocType literally; created docs through `handbuilt.scan_function_tree` on the script wrapped in a function).
- [ ] Failing tests: `test_throw_condition_and_inheritance`, `test_msgprint_raise_exception_and_raise_error`, `test_message_literal_unwrapped`, `test_plain_english_for_simple_field_checks`, `test_other_app_base_not_followed`, `test_server_script_rules_and_created_docs`, integration `test_purchase_order_controller_rules` → implement → pass → full suite → commit `feat(intel): step card rules from Python code and server scripts`.

### Task 3: JavaScript — buttons, dynamic field rules, handlers

**Files:** Create `flowlane/intel/stepcard/js_scan.cjs`, `flowlane/intel/stepcard/jsscan.py`, test `stepcard/test_jsscan.py`.

**Interfaces:**
- `js_scan.cjs`: stdin `{sources: [{key, code}]}` → stdout `{key: {ok, error, buttons, dynamic, handlers, throws}}`; acorn path argv; `ecmaVersion: "latest"` (2020 for acorn 7), `locations`, tolerant (`allowReturnOutsideFunction`, `allowAwaitOutsideFunction`).
- `jsscan.scan_sources(sources) -> dict` (one node call, 20 s timeout; `{}` + note if node / acorn missing); `jsscan.js_sources(doctype)` (form JS on disk, `doctype_js` hooks, enabled Client Scripts); `jsscan.js_items(doctype) -> dict(buttons, dynamic, handlers, rules, notes)` with transitions linked by method.
- [ ] Failing tests: `test_button_method_resolved_through_method`, `test_button_literal_label_and_group`, `test_dynamic_field_rules`, `test_form_handlers_listed`, `test_syntax_error_isolated`, `test_js_never_executed` (a source that would write a file when run leaves no file), integration `test_purchase_order_buttons_link_transitions` → implement → pass → commit `feat(intel): step card buttons and field rules from JavaScript`.

### Task 4: Card assembly, cache, API, signed pack schema 2

**Files:** Create `flowlane/intel/stepcard/card.py`, `flowlane/intel/api/stepcard.py`, test `stepcard/test_card.py`; Modify `signoff/snapshot.py` (`schema`, `step_cards`, lane slices), `signoff/diff.py` (step-card diff), `api/pack.py` (pass cards through).

**Interfaces:**
- `card.build_card(doctype) -> dict` (sections + customisations + notes); `card.get_card(doctype)` (cached by `card.stamp(doctype)`); `card.node_card(cycle, node)` (adds `focus`, `scope` per item, lane / roles); `card.frozen_card(card) -> dict`.
- API `flowlane.intel.api.stepcard.get_step_card(cycle, node)` (Intel Cycle read).
- [ ] Failing tests: `test_card_sections`, `test_cache_invalidated_by_config_change`, `test_subtype_node_scopes_items`, `test_existing_pack_hashes_unchanged`, `test_schema1_lane_slices_unchanged`, `test_new_snapshot_has_frozen_cards`, `test_diff_reports_step_card_changes`, `test_api_requires_read` → implement → pass → full suite → verify → measure card time (PO cold / warm) → commit `feat(intel): step cards api and frozen cards in signed packs`.

### Task 5: UI — Step card tab, pack cards

**Files:** Create `frontend/src/intel/data/stepCard.js` (+ `stepCard.test.js`), `frontend/src/intel/components/StepCard.vue` (+ `StepCard.test.js`, SSR render); Modify `NodeDetailPanel.vue` (tabs; `cycle` prop), `CycleExplorer.vue` (width on card tab), `PackReview.vue` (frozen cards of schema-2 packs), `data/explorer.js` (`stepCardResource`), `vitest.config.js` (vue plugin for SFC tests).
- [ ] vitest: `hides standard items unless mandatory`, `counts hidden standard items per section`, `hides other-subtype items`, `chips by origin`, `renders seven sections` → implement → vitest + build → screenshots p10-*.png → commit `feat(intel): step card view in explorer and pack`.

### Task 6: Demo customisations, docs

**Files:** Create `flowlane/intel/demo/stepcard_demo.py` (idempotent `setup()` / `teardown()`); Modify `flowlane/intel/README.md`, roadmap §4.8 as-built.
- Purchase Order: Custom Fields `custom_capex` (Check) and `custom_budget_code` (Data, depends / mandatory on capex); Property Setter `schedule_date.reqd 0 → 1`; Client Script (GRN button under Create → `make_purchase_receipt`, `toggle_reqd` budget code, `set_query` project); Server Script (Before Submit: capex above 5,00,000 without budget code throws; creates a ToDo); Notification (Submit, capex only, Purchase Manager + owner); Assignment Rule (capex only).
- [ ] setup → verify unchanged (paste) → full suite → screenshots → commit `feat(intel): step card demo customisations` and `docs(intel): step cards`.
