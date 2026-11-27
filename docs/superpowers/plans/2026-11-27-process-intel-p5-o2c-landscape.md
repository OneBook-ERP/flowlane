# Process Intel — Plan 5: Order-to-Cash + landscape Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O2C works end to end (explore → design → sign → govern) with no engine changes beyond catalogue/config, and `/flowlane/intel/landscape` shows the whole ERP: modules as zones (used vs installed-unused), key DocTypes, cross-module hand-offs.

**Architecture:** Seed-only changes for O2C (variants, gates, demo generator extension). Landscape is a new API (`flowlane/intel/graph/landscape.py`) over Intel Transitions + DocType meta + document counts, rendered by a new page with a zone layout.

**Tech Stack:** Frappe v16, Vue 3 + frappe-ui.

**Spec:** `docs/superpowers/specs/2026-11-27-process-intel-design.md` — phase P5 (§8 item 2).

## Global Constraints

- Branch `feat/process-intel`; plain commits, no trailers; explicit paths. Site `intel.localhost`.
- No engine changes for O2C: if one is needed, it must be generic (benefits P2P too) and called out in the report.
- Landscape counts are cached (1 h) — page load never counts transactions synchronously beyond cache.

## Review Focus

1. **O2C variant whose transition is missing on this ERPNext version** → shown "not available on this version", no crash. Task 1 `test_o2c_unavailable_variant_graceful`.
2. **Module with zero documents** → zone shown as "installed, not used", not hidden. Task 3 `test_unused_module_flagged`.
3. **Custom app adding a mapper between modules** → appears as a hand-off. Task 3 `test_custom_transition_becomes_handoff`.

---

### Task 1: O2C catalogue

**Files:** Create `flowlane/intel/catalog/seed/variants_o2c.json`; Modify `seed.py` (load it); Test `flowlane/intel/catalog/test_variants_o2c.py`.

Variants (cycle O2C): **Standard (default):** Quotation → SO; SO → DN; DN → SI; SI → PE (Payment Reference). **Direct SO:** `__new__` → SO. **Lead-led:** Lead → Opportunity; Opportunity → Quotation. **Invoice before delivery:** SO → SI. **Direct invoice:** `__new__` → SI. **Delivery without SO:** `__new__` → DN. **Advance against SO:** SO → PE (Payment Reference). **Sales return:** DN → DN (Return). **Credit note:** SI → SI (Return). **Cancel & amend:** SO → SO (Amend); SI → SI (Amend). Use `method` hints where the extractor shows several transitions for a pair.

- [ ] Steps: tests (`test_o2c_variants_seeded` (10, one default), `test_o2c_steps_available`, `test_o2c_unavailable_variant_graceful`) → implement → pass → commit `feat(intel): O2C variant catalogue`.

### Task 2: O2C demo data + end-to-end

**Files:** Modify `flowlane/intel/demo/generate.py` (add `o2c_per_company=150`; Trading: 58% Quotation→SO, 42% direct SO, 9% SI before DN, 3% returns, 4 SOs submitted by Ravi (Purchase lane) as role violations; Retail: 100% direct SO, 0% invoice-before-delivery), design + sign O2C packs for both companies, extend ground truth; Test `test_generate_small` extended.

- [ ] Steps: test → implement → run generation for O2C only (`run(cycles=("O2C",))` must not duplicate P2P data) → `run_mining(full=True)` → `verify` within ±2pp and exact violation detection; paste output → screenshots of O2C explorer, design, pack, govern → commit `feat(intel): O2C demo data and end-to-end`.

### Task 3: Landscape API

**Files:** Create `flowlane/intel/graph/landscape.py`, `flowlane/intel/api/landscape.py`; Test `flowlane/intel/graph/test_landscape.py`.

**Interfaces:** `build_landscape() -> {"modules": [{"name", "app", "used": bool, "doc_count", "doctypes": [{"name", "is_transaction", "used", "doc_count"}]}], "handoffs": [{"from_module", "to_module", "label", "transitions": [fingerprints], "used": bool}], "cycles": [{"name", "modules": [..]}], "apps": [..]}` — modules from `Module Def` of installed apps excluding core/setup/website/desk-only modules (list in code); transaction DocTypes = submittable; doc counts via `frappe.db.count` cached 1 h; hand-offs = active Mapper/Payment Reference transitions whose from/to modules differ, grouped by module pair, label = top 2 doctype pairs; `used` = from doctype has documents. `@frappe.whitelist() get_landscape()`.

- [ ] Steps: tests (`test_modules_and_counts`, `test_unused_module_flagged`, `test_custom_transition_becomes_handoff` (insert a fake active transition between two modules)) → implement → pass → commit `feat(intel): landscape API`.

### Task 4: Landscape page

**Files:** Create `frontend/src/intel/pages/Landscape.vue`, `frontend/src/intel/diagram/layoutZones.js` (+ test); Modify `router.js` (append `/intel/landscape` name `IntelLandscape`), `IntelHome.vue` (link "Whole ERP map").

**Interfaces:** `layoutZones(landscape, {columns = 5, zoneW = 440, zoneH = 300, gap = 120}) -> {width, height, zones: [{module, x, y, w, h, used, cards: [{doctype, x, y, w, h, used}]}], arrows: [{from_module, to_module, points, path, label, used}]}` — grid placement maximising adjacency of hand-off pairs (greedy: most-connected module first, place neighbours adjacent), cards: transaction doctypes first (max 6 per zone, "+N more"), arrows as bezier between zone edges, unused zones/arrows grey dashed.
Page: zones (used = coloured top strip + doc count; unused = grey dashed), toggles "Show unused modules", "Masters row", click a cycle's zone group → `/intel/cycle/:cycle`; legend.

- [ ] Steps: layoutZones tests (`no zone overlap`, `adjacent pairs placed next to each other when possible`, `deterministic`) → implement → `yarn test && yarn build` → Playwright screenshot `intel-landscape.png` (1600×900, fit) → look and iterate → commit `feat(intel): whole-ERP landscape page`.
