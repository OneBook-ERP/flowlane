# Process Intel — Plan 7: Custom-code parser

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The code scan also finds documents that code builds by hand (`frappe.new_doc`, `frappe.get_doc({"doctype": ...})`), follows `doc_events` hook handlers and `override_doctype_class` / `override_whitelisted_methods`, and shows them as *Code (inferred)* edges. Mining confirms them when a link field is written.

**Architecture:** New AST module beside `extract/mappers.py`; runner adds a `Code` transition kind; hooks resolved from `frappe.get_hooks`; explorer styles inferred edges. P2P/O2C/MFG/INV numbers unchanged.

**Tech Stack:** Python `ast`, Frappe v16, Vue 3.

**Spec:** `flowlane/intel/README.md` § "Custom apps" (gaps to close) + main design `docs/superpowers/specs/2026-11-27-process-intel-design.md` §extraction. User request 2026-11-29: "custom code parser then hrms".

## Global Constraints

- Branch `feat/process-intel`; plain commits, NO Co-Authored-By / session trailers; stage explicit paths; push only when the controller says.
- Site `intel.localhost`; tests use `_Test Intel Co` helpers / pure source strings; never commit test data.
- Code is parsed, never imported or executed.
- New transition kind name: `Code`. Method format: `code:<dotted.module>.<function>:<line>`.
- Inferred edges are never `in_variant` and are hidden by the default explorer filter (R5) unless they come from a non-standard app.
- Skip scanning: `test_*.py`, `node_modules`, `__pycache__`, any `patches` / `tests` / `demo` folder, and the `flowlane/intel` package itself.
- After every backend task: `run_extraction()`, `run_mining(full=True)`, `verify()` → ok True for P2P/O2C/MFG/INV.

## Review Focus

1. **Source DocType cannot be inferred** (plain utility function) → no edge, no crash. T1 `test_unknown_source_skipped`.
2. **Same pair already found as Mapper / Header Link** → no duplicate Code edge; existing edge gains nothing. T2 `test_code_edge_deduped_against_mapper`.
3. **Hook handler path that does not import / file missing** (`"*"` hooks, lambdas, typos) → skipped, run still Done. T2 `test_bad_hook_path_ignored`.
4. **`override_whitelisted_methods` pointing at an ERPNext mapper** → original edge marked `overridden_by`, not removed. T2 `test_override_marks_original`.
5. **Hand-built doc in ERPNext core** (e.g. `work_order.make_stock_entry`) → Code edge, `is_custom_app = 0`, hidden by default. T2 `test_core_code_edge_not_custom`.

---

### Task 1: Hand-built document scanner

**Files:** Create `flowlane/intel/extract/handbuilt.py`, `flowlane/intel/extract/test_handbuilt.py`.

**Interfaces:**
- `scan_source(source: str, module_path: str, source_file: str, controller_doctype: str | None = None) -> list[CodeHit]`
- `CodeHit` dataclass: `from_doctype: str`, `to_doctype: str`, `method: str` (dotted `module.func` or `module.Class.func`), `function: str`, `source_file: str`, `source_line: int`, `link_field: str | None`, `via: str` (`Controller` | `Whitelisted` | `Function`), `is_whitelisted: bool`.
- Target detection: `frappe.new_doc("X")`, `frappe.get_doc({"doctype": "X", ...})`, `frappe.get_doc(dict(doctype="X"))`; literal strings only.
- Source detection, first match wins: (a) `controller_doctype` given and the call is inside a method of the module's Document class → `Controller`; (b) in the same function, `frappe.get_doc("Y", ...)` / `frappe.get_cached_doc("Y", ...)` / `frappe.get_last_doc("Y")` with literal Y ≠ X → `Whitelisted` if decorated `@frappe.whitelist`, else `Function`; else no hit.
- Link field: an assignment `<var>.<field> = self.name` / `= <source_var>.name`, or a dict entry `"<field>": self.name` / `<source_var>.name`, on the target doc (header) or inside `<var>.append("<table>", {...})` (record as `"<table>.<field>"`).
- `controller_doctype_for(path: str) -> str | None`: `.../doctype/<snake>/<snake>.py` → DocType name from the sibling `<snake>.json` `name`.

- [ ] Tests: `test_new_doc_in_controller`, `test_get_doc_dict_target`, `test_source_from_get_doc_in_whitelisted`, `test_unknown_source_skipped`, `test_link_field_header`, `test_link_field_child_append`, `test_self_target_ignored` (X == source) → implement → pass → commit `feat(intel): scan hand-built documents`.

### Task 2: Runner integration — Code kind, hooks, overrides

**Files:** Modify Intel Transition JSON (`kind` + `Code`; new fields `is_custom_app` Check, `inferred_via` Data, `overridden_by` Data); Intel Settings JSON (+ `standard_apps` Small Text, default `frappe\nerpnext\nhrms\ncrm\npayments\nlending\nindia_compliance\neducation\nhealthcare\nwebshop`); `flowlane/intel/extract/runner.py`; `flowlane/intel/extract/mappers.py` (shared walker + skip list); Create `flowlane/intel/extract/hooks.py`; `flowlane/intel/govern/links.py` (Code edges with a header `link_field` mined like Header Link; child `table.field` like item links); tests `extract/test_hooks.py`, extend `extract/test_runner.py`.

**Interfaces:**
- `hooks.handler_targets() -> list[HookTarget(doctype, event, dotted_path, app)]` from `frappe.get_hooks("doc_events")`; skip `"*"`; resolve dotted path to file via `frappe.get_app_path`; parse that function with `handbuilt` using `from_doctype = doctype`, `via = f"Hook:{event}"`. Follow direct calls to functions in the same module one level deep.
- `hooks.doctype_overrides() -> dict[doctype, dotted_class]`: scan that class's file with `controller_doctype = doctype`.
- `hooks.method_overrides() -> dict[original, replacement]`: set `overridden_by` on transitions whose `method` equals the original.
- Runner: `kind="Code"`, `method` per Global Constraints, `app`, `is_custom_app = app not in standard_apps`, `inferred_via`; skip when (from, to) already has a Mapper / Header Link / Link Field edge.
- Graph/design: a Code edge from a custom app marks both steps Configured.

- [ ] Tests: `test_code_edge_deduped_against_mapper`, `test_bad_hook_path_ignored`, `test_hook_handler_edge`, `test_override_marks_original`, `test_core_code_edge_not_custom`, `test_skip_dirs` → implement → migrate → pass → re-extract + mining + verify ok → commit `feat(intel): code-inferred transitions from hooks and overrides`.

### Task 3: Explorer and pack display

**Files:** `frontend/src/intel/diagram/edgeStyle.js` (+ test), source panel component, explorer filter toggle "Code (inferred)", `flowlane/intel/api/explorer.py` (expose `is_custom_app`, `inferred_via`, `overridden_by`, observed count from Intel Edge Stat); `flowlane/intel/README.md` "Custom apps" section updated.

- Style: Code edges dashed violet; label "inferred"; custom-app edges show the app name; edges observed in mining show "seen N×"; `overridden_by` shows "overridden by <app>" on the original edge.
- Default filter: custom-app Code edges shown; core Code edges hidden.

- [ ] vitest for edgeStyle Code cases → implement → build → screenshot explorer → commit `feat(intel): show code-inferred edges`.

### Task 4: Demo custom app

**Files:** new app `apps/intel_custom_demo` in onebook-bench (own git repo, not part of flowlane), installed on intel.localhost only.

- `hooks.py`: `doc_events = {"Sales Order": {"on_submit": "intel_custom_demo.events.make_mr_for_custom"}}`; handler builds a Material Request with `frappe.new_doc`, sets item `sales_order = doc.name`, **only when** `doc.customer == "Demo Custom Customer"` (so existing demo data is unaffected).
- `override_whitelisted_methods` replaces `erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt` with a wrapper.
- Create 5 such Sales Orders for Demo Trading Co; re-extract; mining.
- [ ] Verify: O2C explorer shows SO → MR (inferred, `intel_custom_demo`, seen 5×); PO → PR shows "overridden by intel_custom_demo"; full backend tests pass; `verify()` ok all four cycles → commit demo app in its own repo; commit any flowlane changes.
