# Process Intel — Plan 6: Manufacturing + Inventory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Plan-to-Produce (`MFG`) and Inventory (`INV`) work end to end (explore → design → sign → govern) on intel.localhost, including document sub-types as steps (Stock Entry · Manufacture) and header-link hand-offs (Work Order → Stock Entry).

**Architecture:** Two generic engine extensions — E1 sub-type nodes, E2 Header Link specs — then catalogue data for two cycles and demo data. P2P/O2C behaviour must be unchanged (no discriminator → node id = doctype).

**Tech Stack:** Frappe/ERPNext v16, existing Intel modules, Vue 3.

**Spec:** `docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md` §3–§4 (+ main design `2026-11-27-process-intel-design.md`).

## Global Constraints

- Branch `feat/process-intel`; plain commits, NO trailers; stage explicit paths; no push.
- Site `intel.localhost` only; tests use `_Test Intel Co` helpers and never commit; demo data only for Demo Trading Co / Demo Retail Co.
- Node id format: `doctype` when the member has no discriminator, else `f"{doctype}·{value}"` (U+00B7 middle dot). Labels in UI: "Stock Entry · Manufacture".
- R18 still holds: governance matches by (from node, to node, kind).
- P2P and O2C numbers must not change: after every engine task run `run_mining(full=True)` + `verify()` → ALL OK.

## Review Focus

1. **Doc with an unexpected sub-type value** (e.g. Stock Entry purpose not listed for the cycle) → not a member of the cycle; never crashes. T1 `test_unlisted_subtype_not_member`.
2. **Same doctype, different sub-types in one chain** (SE·Transfer then SE·Manufacture for one WO) → two distinct nodes and edges. T2 `test_two_subtypes_one_chain`.
3. **Header link pointing at a cancelled source** → link mined like mapper links (docstatus rules). T4 `test_header_link_cancelled_source`.
4. **Existing P2P/O2C designs and signed packs** (no discriminator) → identical node ids, hashes unchanged. T2 `test_p2p_snapshot_hash_unchanged`.
5. **Variant step referencing a sub-type with no active transition** → "not available", no crash. T5 `test_mfg_unavailable_variant_graceful`.

---

### Task 1: E1 core — sub-type nodes in catalogue, graph and variants

**Files:** Modify `flowlane/flowlane_intel/doctype/intel_cycle_member/intel_cycle_member.json` (+ `discriminator_field` Data, `discriminator_values` Small Text newline list); Create `flowlane/intel/nodes.py`; Modify `flowlane/intel/graph/cycle_graph.py`, `flowlane/intel/catalog/variants.py`, variant step JSON schema (steps may carry `from_subtype`, `to_subtype`); Test `flowlane/intel/test_nodes.py`, extend `graph/test_cycle_graph.py`.

**Interfaces:**
- `nodes.node_id(doctype: str, subtype: str | None) -> str`; `nodes.split(node_id) -> (doctype, subtype|None)`; `nodes.member_nodes(cycle) -> list[dict(doctype, subtype, lane_hint, is_start, is_end)]` (one entry per listed value, or one with subtype None); `nodes.doc_node(cycle, doctype, doc_or_values) -> str | None` (None when the doc's discriminator value isn't listed → not a member).
- Cycle graph nodes keyed by node id; edges connect node ids; a doctype-level transition (from_doctype→to_doctype) yields edges between every member node of those doctypes only when a variant step (or explicit `subtype` pairing) asks for it — unpaired doctype-level transitions between sub-typed members are emitted with `in_variant False` once per (from node, to node) combination allowed by the variants; document the rule in nodes.py.
- Variant steps: `from_subtype`/`to_subtype` optional; resolution matches transitions by doctype + kind (+ method hint) and keeps the sub-types on the step.

- [ ] Steps: failing tests (`test_node_id_roundtrip`, `test_member_nodes_expand_subtypes`, `test_unlisted_subtype_not_member`, `test_p2p_graph_unchanged` (node ids of P2P graph identical to before)) → implement → migrate → pass; run_mining(full) + verify ALL OK → commit `feat(intel): sub-type nodes in catalogue and cycle graph`.

### Task 2: E1 propagation — design, snapshot, mining, checks, stats

**Files:** Modify `flowlane/intel/design/generate.py`, `regen.py`, `flowlane/intel/api/design.py`, `flowlane/intel/signoff/snapshot.py`, `flowlane/intel/govern/{links.py, cases.py, checks.py, stats.py, report.py}`, Flowlane Map Step JSON (+ `intel_subtype` Data); Tests extend existing modules.

**Interfaces:** Map Step carries `intel_subtype`; step_id for sub-typed steps = node id; snapshot steps include `subtype`; connections `from`/`to` are node ids; Doc Links store `from_subtype`/`to_subtype` (add Data fields to Intel Doc Link) read from the docs' discriminator values at mining time; cases/checks/stats key by node ids; path pair = (from node, to node, kind).

- [ ] Steps: failing tests (`test_two_subtypes_one_chain` (WO→SE·Transfer→SE·Manufacture), `test_p2p_snapshot_hash_unchanged` (rebuild snapshot of signed pack 4ghn6ibsna's map → identical content_hash), `test_check_paths_by_subtype`) → implement → migrate → pass; full mining + verify ALL OK → commit `feat(intel): sub-type nodes through design, sign-off and governance`.

### Task 3: E2 — Header Link specs

**Files:** Modify Intel Link Spec JSON (`kind` option "Header Link"; fields `target_doctype`, `header_field`, `source_doctype`), `flowlane/intel/extract/runner.py` (emit Header Link transitions), `flowlane/intel/govern/links.py` (mine `SELECT name, <header_field> FROM tab<target> WHERE <header_field> IS NOT NULL`), seed `flowlane/intel/catalog/seed/link_specs.json` (+ Work Order.production_plan ← Production Plan; Job Card.work_order ← Work Order; Stock Entry.work_order ← Work Order; Material Request item `production_plan` if present — verify fields in ERPNext v16 JSON; Pick List.sales_order? via locations child — use child spec if header absent); Tests `extract/test_runner.py`, `govern/test_links.py` additions.

- [ ] Steps: failing tests (`test_header_link_transitions_extracted`, `test_header_link_mined`, `test_header_link_cancelled_source`) → implement → migrate → pass → commit `feat(intel): header link specs`.

### Task 4: Manufacturing catalogue (`MFG`)

**Files:** Modify `flowlane/intel/catalog/seed/cycles.json` (+ MFG per roadmap §4.1, anchor Work Order, discriminators: Stock Entry `purpose` ∈ {Material Transfer for Manufacture, Manufacture, Material Consumption for Manufacture, Disassemble}, Material Request `material_request_type` ∈ {Manufacture, Purchase}); Create `seed/variants_mfg.json` (11 variants per §4.1); gates/phrases additions; Test `catalog/test_variants_mfg.py`.

- [ ] Steps: tests (`test_mfg_variants_seeded` (11, one default), `test_mfg_steps_available`, `test_mfg_unavailable_variant_graceful`) → implement → reseed + re-extract → pass; screenshot `/flowlane/intel/cycle/MFG` → commit `feat(intel): manufacturing cycle catalogue`.

### Task 5: Inventory catalogue (`INV`)

**Files:** cycles.json (+ INV per §4.2, anchor Stock Entry; discriminators SE purpose ∈ {Material Transfer, Material Issue, Material Receipt, Repack}, MR type ∈ {Material Transfer, Material Issue}); `seed/variants_inv.json` (10 variants); Test `catalog/test_variants_inv.py`.

- [ ] Steps: tests (`test_inv_variants_seeded` (10), `test_inv_steps_available`) → implement → pass; screenshot `/flowlane/intel/cycle/INV` → commit `feat(intel): inventory cycle catalogue`.

### Task 6: Demo data, designs, packs, verify (MFG + INV)

**Files:** `flowlane/intel/demo/{chains_mfg.py, generate.py, ground_truth.py, verify.py}`; Test `demo/test_generate_small.py` (+ MFG/INV small N on test companies).

Planted mix per roadmap §4.3 (Trading: 70% standard, 20% backflush-without-transfer (not designed → path), 10% direct WO; 3 SE·Manufacture by a Purchase user → role; Inventory: 60% requested transfer, 25% direct transfer (designed in Trading, not in Retail), 10% issues, 5% reconciliations). New demo user "Mohan" (Manufacturing lane). Designs + signed packs per company per cycle, back-dated effective_from with version ordering; ground truth by names; `run(cycles=("MFG","INV"))` doesn't duplicate P2P/O2C.

- [ ] Steps: small-N test → implement → run generation → run_mining(full) → verify ALL OK for all four cycles (paste) → screenshots (explorer, design, pack, govern for MFG and INV) → commit `feat(intel): manufacturing and inventory demo data`.
