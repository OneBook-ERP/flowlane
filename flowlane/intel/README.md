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
- **Files:** `extract/mappers.py` → `iter_modules()` walks `frappe.get_app_path(app)` and reads every
  `.py` file, skipping `test_*.py`, `node_modules`, `__pycache__`, any `patches` / `tests` / `test` / `demo` folder
  and this `flowlane/intel` package. Each file is read and parsed once per run (`extract/scan.py`) and the tree
  is handed to every scanner.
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
`Header Link`, `Manual` (created directly), `Code` (built by hand in code, see below).

**Hand-built documents** (`extract/handbuilt.py`, `extract/hooks.py`, `extract/code_edges.py`):

- Targets: `frappe.new_doc("X")`, `frappe.get_doc({"doctype": "X", ...})`, `frappe.get_doc(dict(doctype="X"))`
  with a literal DocType.
- Source, first match wins: the controller class of `doctype/<x>/<x>.py` (`via = Controller`); a
  `frappe.get_doc("Y", ...)` / `get_cached_doc` / `get_last_doc` in the same function (`Whitelisted` or
  `Function`; the fetched document whose `.name` is written wins over the first one); a `doc_events` handler's
  DocType (`Hook:<event>`, following direct calls in the same module one level deep, when the document is passed
  on); an `override_doctype_class` class. No source, no edge. Child tables and Singles are never edge ends.
- Link field: `<target>.<field> = <source>.name`, a `"<field>": <source>.name` entry, or a child row added with
  `<target>.append("<table>", {...})` (`<table>.<field>`).
- Stored as `kind = Code`, `method = code:<module>.<function>:<line>`, `inferred_via`, and
  `is_custom_app = app not in Intel Settings › Standard Apps` (the app is the handler's own module app). The line is
  part of the method and so of the fingerprint: an upgrade that moves code deactivates and re-adds those rows. A standard-app Code edge on a pair that a
  Mapper / Header Link / Link Field already explains is dropped; a custom app's edge is kept (it is a separate
  automation).
- `override_whitelisted_methods`: the original transition stays and gets `overridden_by = <replacement>` (also a
  whitelisted hand-built Code row, matched on its method without `code:` and the line).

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

Cycles seeded today: **P2P** (Procure to Pay), **O2C** (Order to Cash), **MFG** (Plan to Produce), **INV** (Inventory),
**HTP** (Hire to Pay, payroll) and **EXP** (Expense). HTP and EXP carry `required_app = hrms`: on a site without
HRMS they are still seeded, their missing DocTypes are left out of the graph, mining and cases, and the explorer
says "App not installed".

HRMS link specs (`link_specs.json`):

| From | To | Kind | Where the link lives |
|---|---|---|---|
| Payroll Entry | Salary Slip | Header Link | `Salary Slip.payroll_entry` |
| Additional Salary | Salary Slip | Header Link | `Salary Detail.additional_salary` (earning / deduction row) |
| Employee Advance | Expense Claim | Header Link | `Expense Claim Advance.employee_advance` |
| Payroll Entry, Employee Advance, Expense Claim | Journal Entry | Payment Reference | `Journal Entry Account.reference_type / reference_name` |
| Expense Claim, Employee Advance | Payment Entry | Payment Reference | `Payment Entry Reference.reference_doctype / reference_name` |
| Payroll Entry, Salary Slip, Additional Salary, Expense Claim, Employee Advance, Journal Entry | itself | Amend | `amended_from` |

Journal Entry is sub-typed by `voucher_type` (*Journal Entry* = payroll accrual, *Bank Entry* / *Cash Entry* = payment).
Every document belongs to at most one cycle (R30). A Payment Entry by `party_type` (Supplier → P2P, Customer → O2C,
Employee → EXP, except an employee payment against a journal). A Journal Entry by what its accounts rows reference
(`nodes.CHILD_FILTERS`): Payroll Entry → HTP, Expense Claim / Employee Advance → EXP, both → HTP, neither → no cycle.
The Journal Entry Account spec only maps the HRMS reference types, so ERPNext's own journal references stay unmapped.
A member row flagged `system_booked` (HTP's accrual journal, booked by HRMS inside the HR user's slip submission) is not
role-checked; the case notes the skip. An Expense Claim advance row links advance → claim only when it allocates an amount.

## 4. Real documents (governance)

Governance reads what users actually did (`govern/links.py`, `cases.py`, `checks.py`):

1. **Link mining**: item-row link fields, header links and payment references become
   **Intel Doc Link** rows (source doc → target doc, kind, sub-types).
2. **Cases**: links are walked from the cycle anchor into one chain per business case
   (e.g. MR → PO → PR → PI → PE).
3. **Checks** against the signed pack in force for that company and date:
   - **Path**: (from step, to step, kind) not in the design
   - **Role**: submitter's lane not the designed owner
   - **Approval**: workflow state skipped (an approval an app keeps in a field, such as Expense Claim
     `approval_status`, is checked only through a Workflow rule in the signed design; otherwise the case notes it)
4. **Intel Exception** rows with justification workflow; audit PDF/CSV per pack.

Optional live capture (`govern/capture.py`, off by default) records Intel Events on every save /
submit / cancel; steps outside ERPNext come from manual entries or an **Intel Import Source**.

## Custom apps

**Captured automatically**

- `get_mapped_doc` calls in a custom app: new edges tagged with that app, file and line.
- Documents built by hand (`frappe.new_doc(...)` / `frappe.get_doc({"doctype": ...})`), in controllers, whitelisted
  functions, `doc_events` handlers and `override_doctype_class` classes: *Code (inferred)* edges.
- `override_whitelisted_methods`: the original edge shows "overridden by <app>".
- New DocTypes from a custom app: appear once added as members of a cycle (one catalogue line).
- `doc_events` hooks on member DocTypes: shown as markers, and their handlers are parsed as above.
- Workflows, permissions, scripts and custom fields: read from the database whichever app made them.
- Runtime behaviour: mining reads real records, so any chain that fills a link field is governed,
  however the custom code created it.

**How inferred edges are shown and governed**

- Explorer: dashed violet, labelled "inferred · <app> · seen N×" (N = Doc Links mined between the two DocTypes,
  all companies; links stored under a Mapper of the same pair count too, so N is per pair, not per hook). Custom-app Code edges always show; the many ERPNext / Frappe ones appear only with the
  *Code (inferred)* filter. The node panel lists them under "From code" with file and line.
- Code edges are never part of a variant, so they never enter a design or a signed pack by themselves.
- A custom-app Code edge marks both steps *Configured* in a new design.
- Mining: custom-app Code edges are mined last (a pair a Mapper also explains keeps the Mapper kind), and only
  through a field that really points at the source: a Link whose options are the source DocType, or a Dynamic Link
  filtered on its DocType column (`doctype_field=<col>`). A Data field or a Link to another DocType keeps the edge
  on the map but is never mined. Standard-app Code edges are not mined. For path checks a Code link counts as a creation link, like a
  Mapper or Header Link.

**Demo:** the `intel_custom_demo` app (own repo, installed on the demo site only) raises a draft Material Request
from `Sales Order.on_submit` for "Demo Custom Customer" and overrides `make_purchase_receipt`.
`intel_custom_demo.demo.make_orders()` creates five such orders and records them in the ground truth
(`custom_code`), so `verify()` expects their five O2C cases and the five SO -> MR links. A custom Code edge to a
DocType outside the cycle (Material Request in O2C) is listed in the step panel under "From code".

**Not captured from code (current limits)**

- Calls whose DocType is a variable, documents built more than one call away from a hook handler, and
  `frappe.get_doc` sources fetched in a different function.
- Custom `postprocess` logic: stored as text, not interpreted.
- A replacement method's own logic (`override_whitelisted_methods`): only the override is recorded.

## Where things live

| Folder | Responsibility |
|---|---|
| `extract/` | Code scan (`mappers.py`, `handbuilt.py`, `hooks.py`, `code_edges.py`), dashboards, extraction runner |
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
