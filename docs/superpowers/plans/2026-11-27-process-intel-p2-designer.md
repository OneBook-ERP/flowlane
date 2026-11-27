# Process Intel — Plan 2: Designer (To-Be map, gaps, rules, roles, scope) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A consultant opens `/flowlane/intel/design/:map`, generates a company's P2P To-Be from chosen variants, sees only the differences from standard by default, and records gaps (with acceptance tests), rules, role matrix and out-of-scope items — all stored on a Flowlane Process Map linked to Intel transitions.

**Architecture:** Hybrid model (spec §4 C). Flowlane DocTypes get link/state fields; Intel design entities are new DocTypes keyed to the Process Map. Generation, regeneration-diff and cloning live in `flowlane/intel/design/`. A design API returns a graph JSON compatible with Plan 1's `layoutCycle` plus overlays. New Vue page under `frontend/src/intel/`.

**Tech Stack:** Frappe v16, Vue 3 + frappe-ui, existing `layoutCycle` (elkjs), vitest.

**Spec:** `docs/superpowers/specs/2026-11-27-process-intel-design.md` — spec phase P2 (§6.3, §6.4, §7.3, §8 item 5).

## Global Constraints

- Branch `feat/process-intel`; plain commit messages, **no trailers**; stage explicit paths.
- Site `intel.localhost` only. Dev server: `bench --site intel.localhost serve --port 8001`.
- Classic Flowlane behaviour for non-Intel maps must not change. Intel maps (`intel_role = "To-Be Design"`) are read-only in classic Flowlane: `flowlane.api.map.save_steps` raises for them.
- Scope = (cycle, company): at most one non-archived To-Be design map per (intel_cycle, intel_company).
- Gap `acceptance_test` is required.
- Never auto-delete managed or manual elements on regenerate; never touch Manual or `intel_override` elements.
- Reuse Plan 1 interfaces: `build_cycle_graph(cycle)`, `site_config.lane_for/workflows_for/markers_for/gate_states`, `resolve_variant_steps(name, cycle)`, `layoutCycle(graph)`, `edgeStyle`.

## Review Focus

1. **Editing an Intel map through the classic editor** → rejected with a clear message; classic maps unaffected. Pinned in Task 1 (`test_save_steps_rejects_intel_map`, `test_save_steps_still_works_for_classic_map`).
2. **Generating twice for the same (cycle, company)** → second call returns the existing map, no duplicate. Pinned in Task 3 (`test_generate_is_idempotent_per_scope`).
3. **Regenerate after an extractor change that deactivates a transition used by the design** → proposal "no longer available", connection kept, not deleted. Pinned in Task 4 (`test_inactive_transition_proposed_not_deleted`).
4. **Overridden connection during regenerate** → excluded from proposals. Pinned in Task 4 (`test_overridden_connection_untouched`).
5. **Variant deselected while it carries gaps** → steps stay (gaps not orphaned); proposal lists removal for consultant to apply. Pinned in Task 4 (`test_deselect_variant_keeps_gapped_steps`).

---

### Task 1: Flowlane field extensions and classic-editor guard

**Files:**
- Modify: `flowlane/flowlane/doctype/flowlane_map_step/flowlane_map_step.json` (+ `intel_state` Select: blank/Standard/Configured/Gap/Manual; `intel_managed` Check)
- Modify: `flowlane/flowlane/doctype/flowlane_step_connection/flowlane_step_connection.json` (+ `intel_transition` Link Intel Transition; `intel_variant` Link Intel Variant; `intel_state` Select: blank/Standard/Deviation/Configured/Manual; `intel_override` Check)
- Modify: `flowlane/flowlane/doctype/flowlane_process_map/flowlane_process_map.json` (+ `intel_cycle` Link Intel Cycle; `intel_role` Select: blank/"To-Be Design"; `intel_company` Link Company; `intel_variants` Small Text JSON list of selected variant names; `intel_archived` Check)
- Modify: `flowlane/api/map.py` — `save_steps` guard
- Test: `flowlane/intel/design/test_guard.py`

**Interfaces:** Produces `flowlane.intel.design.guard.assert_not_intel_map(map: str) -> None` (raises `frappe.PermissionError`-style `frappe.ValidationError` with message "This map is managed by Process Intel — edit it in /flowlane/intel/design/<map>").

- [ ] **Step 1: Failing tests** `test_save_steps_rejects_intel_map`, `test_save_steps_still_works_for_classic_map` (existing Flowlane round-trip on a map with blank `intel_role`).
- [ ] **Step 2: Run** `bench --site intel.localhost run-tests --app flowlane --module flowlane.intel.design.test_guard` → FAIL.
- [ ] **Step 3: Implement** fields (all non-mandatory, hidden in classic desk form via `depends_on: intel_role` where sensible), guard called first in `save_steps`; `bench --site intel.localhost migrate`.
- [ ] **Step 4: Run** new tests + existing Flowlane tests (`flowlane.api.test_summary`, `flowlane.api.test_templates`, doctype tests) → PASS.
- [ ] **Step 5: Commit** `feat(intel): link fields on Flowlane maps and classic-editor guard`.

### Task 2: Design entity DocTypes

**Files:** Create DocTypes in `flowlane/flowlane_intel/doctype/`: `intel_gap`, `intel_rule`, `intel_role_matrix_row`, `intel_scope_item`. Test: `flowlane/intel/design/test_entities.py`.

**Interfaces (fields exactly):**
- Intel Gap: `process_map` (Link Flowlane Process Map, reqd), `map_step` (Link Flowlane Map Step), `gap_type` (Select: Custom Field/Print Format/Custom DocType/Workflow/Report/Notification/Integration/Other, reqd), `title` (Data, reqd), `acceptance_test` (Small Text, reqd), `status` (Select: Open/Built/Verified, default Open), `owner_user` (Link User), `verified_by` (Link User), `verified_on` (Datetime), `evidence` (Data).
- Intel Rule: `process_map` (reqd), `map_step`, `rule_type` (Select: Approval/Setting/Validation/Other), `plain_text` (Small Text, reqd), `source` (Select: Workflow/Setting/Custom/Consultant), `source_ref` (Data), `machine_checkable` (Check), `rule_field`, `rule_op`, `rule_value` (Data; set for parsed workflow conditions), `approving_lane` (Data).
- Intel Role Matrix Row: `process_map` (reqd), `lane` (Data, reqd), `doctype_name` (Link DocType, reqd), `action` (Select: Create/Approve/Submit/Cancel, reqd), `frappe_roles` (Small Text), `users` (Small Text, comma list). Unique (process_map, lane, doctype_name, action).
- Intel Scope Item: `process_map` (reqd), `kind` (Select: Out of scope/Assumption), `text` (Small Text, reqd).
- Validation: setting a Gap to Verified sets `verified_by`/`verified_on` to session user/now if empty.
- Permissions: Intel Consultant + System Manager full; Intel Approver, Process Analyst read.

- [ ] Steps: failing tests (`test_gap_requires_acceptance_test`, `test_verified_stamps_user`, `test_role_row_unique`) → run → implement → migrate → pass → commit `feat(intel): design entity doctypes`.

### Task 3: Hierarchy and To-Be generation

**Files:** Create `flowlane/intel/design/__init__.py`, `hierarchy.py`, `generate.py`; Test `flowlane/intel/design/test_generate.py`.

**Interfaces:**
- `hierarchy.ensure_design_parent(cycle: str) -> str` → Sub Process name. Creates if missing: Flowlane Client `client_name` = default Company name (`frappe.defaults.get_global_default("company")`, fallback "Process Intel"); Flowlane Process `process_name` = Intel Cycle `title` under that client; Flowlane Sub Process `title` = "To-Be Design" under that process.
- `generate.generate_tobe(cycle: str, company: str, variant_names: list[str] | None = None) -> str` → Process Map name. If a non-archived map exists for (cycle, company) return it unchanged. `variant_names=None` → the cycle's default variant. Creates map (`map_type` To-Be, `direction` Left-to-Right, `intel_role` "To-Be Design", `intel_cycle`, `intel_company`, `intel_variants` JSON, `map_title` "<Cycle title> — <company>"), then calls `apply_variants(map, variant_names)`.
- `generate.apply_variants(map: str, variant_names: list[str]) -> dict` → `{"added_steps": int, "added_connections": int}`. For every step of each selected variant (resolved via `resolve_variant_steps`): ensure a Map Step per DocType node (`step_id` = doctype or "START" for `__new__`, `step_name` = doctype label or "Start", `erpnext_doctype`, `node_type` "Start/End" for `__new__` else "Process/Task", `lane_role` = Flowlane Lane Role named after `lane_for(doctype, hint)["lane"]` — create the Lane Role if missing, `intel_managed` 1, `intel_state` Standard, or Configured when `markers_for` has any count > 0 or `workflows_for` non-empty); ensure one Step Connection per (from step, to step) carrying `intel_transition` (the resolved transition), `intel_variant`, `intel_state` = Standard if the variant `is_default` else Deviation, `label` = variant name for deviations. Self-loop steps (Return/Amend) are not connections — skip them (lifecycle covers rework). Never duplicates on re-run.
- `generate.suggest_rules_and_roles(map: str) -> dict` — creates Intel Rule rows from active Workflows on the map's DocTypes (one per transition with a condition; parsed ones set `machine_checkable` + `rule_field/op/value`, `approving_lane` = family of `allowed` role, `source` Workflow) and from gate states (`source` Setting, `plain_text` = gate `plain_label` + current value); creates Intel Role Matrix Rows from DocPerm (lane family × doctype × Create/Submit/Cancel, `frappe_roles` comma list) and Workflow `allowed` roles (Approve). Idempotent. Called at the end of `generate_tobe`.

- [ ] Steps: failing tests — `test_generate_creates_hierarchy_and_map` (map exists with intel fields; parent chain Client→Process→Sub Process), `test_default_variant_steps` (P2P default → steps MR, PO, PR, PI, PE; connections MR→PO, PO→PR, PR→PI, PI→PE, all Standard), `test_deviation_variant_marked` (add "Skip receipt" → PO→PI connection intel_state Deviation, label "Skip receipt"), `test_generate_is_idempotent_per_scope`, `test_rules_and_roles_suggested` (≥1 Role Matrix Row with action Submit for Purchase Order lane Purchase; a Setting rule for pr_required) → run → implement → pass → commit `feat(intel): generate To-Be design from variants`.

### Task 4: Regenerate proposals, override tracking, clone

**Files:** Create `flowlane/intel/design/regen.py`, `flowlane/intel/design/clone.py`; Test `test_regen.py`, `test_clone.py`.

**Interfaces:**
- `regen.compute_proposals(map: str) -> list[dict]` — each `{"id": str (stable hash), "action": "add_connection"|"unavailable"|"remove_variant_connection", "from": doctype, "to": doctype, "variant": name, "transition": fingerprint|None, "reason": str}`. Sources: selected variants' steps not present as connections (add); managed connections whose transition is inactive (unavailable — never removal); managed connections whose variant is no longer selected (remove_variant_connection — only if the connection's steps carry no Intel Gap; otherwise reason "has gaps — kept"). Excludes `intel_override = 1` and Manual connections.
- `regen.apply_proposals(map: str, ids: list[str]) -> dict` — applies only listed ids; "unavailable" keeps the connection and appends " (not available on this version)" to its `label`; removal deletes only the connection, never steps with gaps.
- `regen.mark_override(connection_name: str) -> None` — sets `intel_override = 1` (called by design API on structural edits).
- `clone.clone_design(map: str, company: str) -> str` — copies steps, connections (with links), gaps (status reset to Open), rules, role rows, scope to a new map for (cycle, company); refuses if that scope already has a map.

- [ ] Steps: failing tests — `test_add_proposal_after_variant_selected`, `test_inactive_transition_proposed_not_deleted`, `test_overridden_connection_untouched`, `test_deselect_variant_keeps_gapped_steps`, `test_apply_only_selected_ids`, `test_clone_to_second_company` (new map, gaps Open, original untouched), `test_clone_refuses_existing_scope` → run → implement → pass → commit `feat(intel): regenerate proposals, overrides and company clone`.

### Task 5: Design API

**Files:** Create `flowlane/intel/api/design.py`; Test `flowlane/intel/api/test_design.py`.

**Interfaces (all `@frappe.whitelist()`, Intel Consultant/System Manager for writes, + Intel Approver/Process Analyst read):**
- `list_designs() -> list[{map, cycle, company, title, variants, counts:{deviations,gaps_open,rules,roles}}]`
- `create_design(cycle, company, variants: list|None) -> str`
- `get_design(map) -> {map, cycle, company, variants_selected, graph, gaps, rules, roles, scope, summary, proposals}` where `graph` has the same shape as `get_cycle_graph` (`lanes, nodes, edges, variants, notes`) built from the map's steps/connections: node `id` = erpnext_doctype or "__new__", plus `step` (Map Step name), `intel_state`, `gap_count`; edge `id` = connection name, `from/to` doctypes, `kind` from transition, `in_variant` True, `intel_state`, `variant`, `override`, `label`. `summary` = `{"standard_steps", "deviations", "gaps_open", "rules", "role_rules", "text": "Standard P2P + N deviations + M gaps + K rules + L role rules"}`.
- `set_variants(map, variants: list)` → updates `intel_variants`, returns `compute_proposals(map)`.
- `apply_proposals(map, ids: list)`.
- CRUD: `save_gap(doc: dict)`, `delete_gap(name)`, `save_rule(doc)`, `delete_rule(name)`, `save_role_row(doc)`, `delete_role_row(name)`, `save_scope(doc)`, `delete_scope(name)`; each validates `process_map` is an Intel map and returns the saved row.
- `add_manual_step(map, label, lane, after_doctype|None) -> step name` (intel_state Manual, no transition; optional connection from after_doctype, Manual).
- `clone_design(map, company) -> str`.

- [ ] Steps: failing tests — `test_get_design_shape` (graph nodes/edges counts match steps/connections; summary text for default+Skip receipt = "Standard P2P + 1 deviations + 0 gaps + …"), `test_gap_crud_marks_step_gap_state` (adding an Open gap → node intel_state "Gap"; Verified → back to prior state), `test_manual_step`, `test_permissions` (a user with only Intel Approver can `get_design` but `save_gap` raises) → run → implement → pass → commit `feat(intel): design API`.

### Task 6: Designer UI

**Files:** Modify `frontend/src/router.js` (append `/intel/design/:map`, name `IntelDesign`); Create `frontend/src/intel/pages/DesignEditor.vue`, `frontend/src/intel/data/design.js`, `frontend/src/intel/diagram/designStyle.js` (+ test), `frontend/src/intel/components/VariantPicker.vue`, `GapPanel.vue`, `RulesPanel.vue`, `RoleMatrix.vue`, `ScopePanel.vue`, `ProposalsPanel.vue`, `NewDesignDialog.vue`; Modify `frontend/src/intel/pages/IntelHome.vue` (designs list + "New design" per cycle → NewDesignDialog with company select and default variant pre-ticked).

**Interfaces:**
- `designStyle(item, { differencesOnly }) -> { fill, stroke, width, dash, opacity }`: Standard → stroke `#94a3b8`, opacity 0.35 when `differencesOnly` else 1; Deviation → `#c2410c`, width 2.5; Configured → `#2457a6`; Gap node → border `#b45309` 2px + gap count badge; Manual → dashed `6 4` `#6b6b6b`.
- Page layout: header (cycle · company · summary text · "Differences only" toggle default ON · "Submit for review" disabled placeholder for Plan 3), left = map (layoutCycle on `graph`, edges beneath nodes), right = tabs Variants / Gaps / Rules / Roles / Scope / Proposals (badge count). Clicking a node opens its gaps/rules filtered + "Add gap" (gap_type, title, acceptance_test required). Variant picker change → `set_variants` → proposals tab opens with checkboxes → apply.

- [ ] Steps: failing `designStyle` tests → implement → `yarn test && yarn build` → browser-verify with headless Playwright (login Administrator / Intel#Test123): create design for P2P / Demo Trading Co, tick "Skip receipt", apply proposal, add a gap on Purchase Receipt ("GRN print format", "Prints vehicle no and gate entry no"), screenshot `intel-design.png` (differences only) and `intel-design-full.png` into the scratchpad; look at them and iterate → commit `feat(intel): designer page`.
