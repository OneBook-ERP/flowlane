# Process Intel — how the logic is fetched

Process Intel builds a business-process map (P2P, O2C, Manufacturing, Inventory, …) from what a
site actually contains, then lets a team design, sign and govern it. This page explains where each
piece of the map comes from.

```
1. Code (Python files of every installed app) ─┐
2. Site configuration (database)               ─┼─► Intel Transition ─► Cycle graph ─► Explorer / Designer / Signed Pack
3. Intel catalogue (seed JSON in this app)     ─┘                             ▲
4. Real documents (database)  ───────────────────── mining ──────────────────┘  Governance
```

Run the extraction from the **Re-scan** button on `/flowlane/intel` (Code scan panel), or `flowlane.intel.extract.runner.run_extraction()`.
Each run is recorded as an **Intel Extractor Run** (apps scanned, counts, diff since the last run).

## 1. Code

Entry point: `extract/runner.py` → `_extract()`.

- **Apps:** `frappe.get_installed_apps()`. Every installed app is scanned: frappe, erpnext, hrms,
  india_compliance and any client custom app. Nothing is hard-coded to ERPNext.
- **Files:** `extract/mappers.py` → `scan_app()` walks `frappe.get_app_path(app)` and reads every
  `.py` file, skipping `test_*.py`, `node_modules` and `__pycache__`.
- **Method:** the files are parsed with Python's `ast` module. Code is never imported or run.
  The scanner finds every `get_mapped_doc(...)` call (Frappe's standard "make the next document"
  helper), including mapping dicts held in local variables or built up by subscript assignment.
- **One call yields:** from DocType → to DocType, the dotted method path, app, file and line,
  conditions (`docstatus == 1` → source must be submitted, partial quantities, `postprocess`), and
  the link field written back on the target (e.g. `purchase_order` on Purchase Receipt Item).
- **Unresolvable calls** (DocType held in a variable) are stored as `? → ?` with
  `is_dynamic = 1`, never guessed.

Each edge becomes one **Intel Transition** row keyed by
`fingerprint = sha1(from | to | kind | method)`, so re-runs report what was added or removed.
Transition kinds: `Mapper`, `Dashboard`, `Link Field`, `Payment Reference`, `Return`, `Amend`,
`Header Link`, `Manual` (created directly).

## 2. Site configuration

Read live from the database (`graph/site_config.py`, `design/generate.py`).

| What | Source | Used for |
|---|---|---|
| Lanes | DocPerm / Custom DocPerm: which roles can create or submit | Swimlanes, grouped into role families (Purchase, Stock, Accounts, …) |
| Approvals | Active `Workflow` per DocType (states, transitions, conditions) | Approval steps; frozen into signed packs |
| Setting gates | Settings fields such as Buying Settings `po_required` | Edge on/off for this site |
| Customisation markers | Custom Field, Property Setter, Server Script, Client Script, Print Format, `doc_events` hooks | The **Configured** badge and step detail |
| Dashboard links | `frappe.get_meta(dt).get_dashboard_data()` | Extra links not expressed as mapper calls |

**Standard vs Configured:** a step is *Configured* when its DocType has an active workflow, a
Server/Client Script, or user-made Custom Fields / Property Setters (`is_system_generated = 0`).
Fields that apps install themselves do not count, so a plain ERPNext site reads as Standard.

## 3. Intel catalogue

Code does not know what a "cycle" is, so this app seeds it (`catalog/seed/*.json`, loaded by
`catalog/seed.py` on migrate):

- **Cycles** (`cycles.json`): member DocTypes, lane hints, start/end and anchor documents, and
  sub-type discriminators (e.g. Stock Entry `purpose`, so *Stock Entry · Manufacture* is its own step).
- **Variants** (`variants_*.json`): named business paths, such as "Standard", "Direct PO" or "Backflush".
- **Link specs** (`link_specs.json`): links that are not `get_mapped_doc` calls, such as Payment
  Entry references, returns, amendments, and header fields like `Stock Entry.work_order`.
- **Setting gates and phrases**: which settings switch an edge, and plain-English text for status rules.
- **Created directly**: every standalone member DocType also gets a `Manual` edge from "new".

## 4. Real documents (governance)

Governance reads what users actually did (`govern/links.py`, `cases.py`, `checks.py`):

1. **Link mining**: item-row link fields, header links and payment references become
   **Intel Doc Link** rows (source doc → target doc, kind, sub-types).
2. **Cases**: links are walked from the cycle anchor into one chain per business case
   (e.g. MR → PO → PR → PI → PE).
3. **Checks** against the signed pack in force for that company and date:
   - **Path**: (from step, to step, kind) not in the design
   - **Role**: submitter's lane not the designed owner
   - **Approval**: workflow state skipped
4. **Intel Exception** rows with justification workflow; audit PDF/CSV per pack.

Optional live capture (`govern/capture.py`, off by default) records Intel Events on every save /
submit / cancel; steps outside ERPNext come from manual entries or an **Intel Import Source**.

## Custom apps

**Captured automatically**

- `get_mapped_doc` calls in a custom app: new edges tagged with that app, file and line.
- New DocTypes from a custom app: appear once added as members of a cycle (one catalogue line).
- `doc_events` hooks on member DocTypes: shown as markers (which events are hooked).
- Workflows, permissions, scripts and custom fields: read from the database whichever app made them.
- Runtime behaviour: mining reads real records, so any chain that fills a link field is governed,
  however the custom code created it.

**Not captured from code (current limits)**

- Documents built by hand (`frappe.new_doc(...)` / `frappe.get_doc({"doctype": ...})` then `insert()`).
  ERPNext does this too, which is why Header Link specs exist.
- Logic inside hook handlers (e.g. "on_submit of Sales Order, create a Material Request"): only the
  hook's existence is shown.
- `override_doctype_class` and `override_whitelisted_methods`: not followed; the ERPNext original
  is still shown.
- Custom `postprocess` logic: stored as text, not interpreted.

The custom-code parser (next work item) closes the first two gaps by detecting hand-built
documents and following hook handlers, shown as *Custom code (inferred)* edges that mining confirms.

## Where things live

| Folder | Responsibility |
|---|---|
| `extract/` | Code scan (`mappers.py`), dashboards, extraction runner |
| `catalog/` | Seed data and variant resolution |
| `graph/` | Cycle graph, site configuration, lifecycle, landscape |
| `nodes.py` | Node ids (`DocType` or `DocType·sub-type`) and membership rules |
| `design/` | To-Be design generation, regeneration, cloning, write guard |
| `signoff/` | Canonical snapshot, hashes, diff, signed pack, PDF, SVG sanitiser |
| `govern/` | Capture, back-fill, link mining, cases, checks, stats, audit report |
| `api/` | Whitelisted endpoints for the `/flowlane/intel` pages |
| `demo/` | Demo-data generator, ground truth and `verify()` |

Design docs: `docs/superpowers/specs/2026-11-27-process-intel-design.md` and
`docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md`.
