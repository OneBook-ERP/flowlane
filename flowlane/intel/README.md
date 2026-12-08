# Process Intel — how the logic is fetched

Process Intel builds a business-process map (P2P, O2C, Manufacturing, Inventory, …) from what a
site actually contains, then lets a team design it, register requirements and gaps, sign it in two
stages, test it and audit the build. This page explains where each piece comes from and how each
feature works. For the product overview and a visual tour see the [app README](../../README.md); the
method is the [OneBook Requirement & Solution Standard](../../docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md).

```
1. Code (Python via ast, form JS via acorn) ─┐
2. Site configuration (database)            ─┼─► Intel Transition ─► Cycle graph ─► Explorer / Designer
3. Intel catalogue + OneBook catalog (seed) ─┘                          │            Step cards (per step)
                                                                        ▼
               Register (requirements, gap elements, fix types) ─► Signed packs A / B ─► Client / builder document
                                                                        │
                                   Acceptance tests ─► UAT runs ─► Audit (completeness, traceability)
4. Real documents (database) ── mining ──► statistics, UAT evidence; governance (on hold)
```

Run the extraction from the **Re-scan** button on `/flowlane/intel` (Code scan panel), or `flowlane.intel.extract.runner.run_extraction()`.
Each run is recorded as an **Intel Extractor Run** (apps scanned, counts, diff since the last run).

## Pages

| Page | Route (under `/flowlane`) | Section below |
|---|---|---|
| Home: cycles, designs, code scan | `/intel` | — |
| Cycle explorer and step cards ([screenshot](../../docs/images/step-card.png)) | `/intel/cycle/<CYCLE>` | 1–3, *Step cards* |
| Whole ERP map ([screenshot](../../docs/images/landscape.png)) | `/intel/landscape` | — |
| Design (to-be) ([screenshot](../../docs/images/design-p2p.png)) | `/intel/design/<map>` | *Requirement register* |
| Requirement register ([screenshot](../../docs/images/register.png)) | `/intel/design/<map>/register` | *Requirement register* |
| Client / builder document ([screenshot](../../docs/images/client-vs-builder.png)) | `/intel/design/<map>/client`, `/builder` | *Requirement register* (Views) |
| Acceptance tests ([screenshot](../../docs/images/acceptance-tests.png)) | `/intel/design/<map>/tests` | *Acceptance tests* |
| UAT runs ([screenshot](../../docs/images/uat-run.png)) | `/intel/design/<map>/uat` | *Acceptance tests* |
| Audit ([screenshot](../../docs/images/audit.png)) | `/intel/design/<map>/audit` | *Acceptance tests* |
| Catalog & inventories ([screenshot](../../docs/images/settings-inventory.png)) | `/intel/design/<map>/inventories` | *OneBook standard catalog* |
| Signed pack A / B ([A](../../docs/images/pack-stage-a.png), [B](../../docs/images/pack-stage-b.png)) | `/intel/pack/<pack>` | *Requirement register* (Two-step sign-off) |
| Governance (on hold) | `/intel/govern/<pack>` | 4 |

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
- **JavaScript** (form JS, `doctype_js` hooks, Client Scripts) is not part of the extractor run: step cards parse it
  on demand with acorn (see *Step cards*).

Each edge becomes one **Intel Transition** row keyed by
`fingerprint = sha1(from | to | kind | method)`, so re-runs report what was added or removed.
Transition kinds: `Mapper`, `Dashboard`, `Link Field`, `Payment Reference`, `Return`, `Amend`,
`Header Link`, `Manual` (created directly), `Code` (built by hand in code, see below), `Status Change` (a status move
of one document, see *Status-based cycles*).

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
**HTP** (Hire to Pay, payroll), **EXP** (Expense), **LEAD** (Lead management) and **DEAL** (Deal pipeline). HTP and EXP
carry `required_app = hrms`, LEAD and DEAL `required_app = crm`: on a site without the app they are still seeded, their
missing DocTypes are left out of the graph, mining and cases, and the explorer says "App not installed".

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

## Status-based cycles (Frappe CRM)

A Frappe CRM lead or deal is one document that moves through statuses, so its steps are its statuses
(`flowlane/intel/status.py`, roadmap §4.7):

- **Status log spec** (`catalog/seed/status_logs.json`): per DocType, the status field, the status records and their
  order (`CRM Deal Status.position`, `type`), and the log child table with its from / to / date / user columns
  (`CRM Status Change Log`: `from`, `to`, `from_date`, `to_date`, `log_owner`). Any status-logged DocType reuses it with
  one row.
- **Nodes:** a cycle member flagged `status_flow` is one node per status record, in position order: `CRM Deal·Won`,
  shown "CRM Deal · Won". Type Open marks a start node, Won / Lost an end node. The explorer draws them as a state
  machine (one row, Won and Lost stacked at the end, back-moves below).
- **Transitions:** one `Status Change` transition per status-flow DocType; variants name the moves (status pairs).
- **Walks:** at case build the log is read per document: the first row's `from`, then each row's `to` at its `to_date`
  by its `log_owner`. A move CRM makes without a log row (`convert_to_deal` sets the lead Qualified with `db_set`) is an
  *unlogged* move: path-checked, never role-checked, noted on the case. Moves are never stored as Doc Links or Events.
- **Links between documents** attach at a moment: Lead → Deal reads the lead's (logged) status when the deal was created
  and the deal's first status (`CRM Lead·Qualified → CRM Deal·Qualification`); Deal → Quotation reads the deal's status
  when the quotation was made (`CRM Deal·Won → Quotation`).
- **Cycles:** LEAD (anchor CRM Lead; CRM Deal is its plain end node) and DEAL (anchor CRM Deal; CRM Lead is a plain start
  node, Quotation a plain end node into O2C). Each document's walk is measured once, in its home cycle.
- **Company:** CRM documents have no company. A case (and a mined link into such a document) takes the company of the
  owner field's user (`lead_owner` / `deal_owner`, else `owner`) from their Intel User Lane valid at the document's
  creation, else their earliest lane, else the site default (Global Defaults); never session defaults. It is re-resolved
  each run until the case is governed by a pack, then frozen on the case (`nodes.COMPANY_OWNER_FIELDS`). LEAD/DEAL stats and the drawer count a lead → deal hand-off by case membership.
- **Time:** each status move and later link is judged by the pack in force when it happened; a deal created before the
  first signature is governed from its first step after it.
- **Untrusted history:** an entry without a log row (no log, or CRM's one-minute catch-up first row) and a move into or
  out of a status that no longer exists are noted on the case, not path-checked; the pack page warns when signed statuses
  no longer exist.
- **Checks:** Path — an undesigned move (a deal jumping Qualification → Won), entry status or hand-off. Role — each logged
  move is action `Status Change` for the move's user (design role rows: lanes that may write the DocType). Approval —
  none (CRM documents are never submitted).
- **Stats:** a move's edge stat is the time spent in the from-status; node stats count status visits per month.

CRM link specs (`link_specs.json`):

| From | To | Kind | Where the link lives |
|---|---|---|---|
| CRM Lead | CRM Deal | Header Link | `CRM Deal.lead` (explains CRM's hand-built `create_deal`) |
| CRM Deal | Quotation | Header Link | `Quotation.crm_deal` (Data field of the ERPNext CRM integration; DEAL claims a quotation only when it is set) |

## 4. Real documents (governance — on hold)

Post-go-live governance is built but **on hold**: it is not part of the current delivery. Link mining (step 1 below) still feeds cycle statistics and UAT evidence.

Governance reads what users actually did (`govern/links.py`, `cases.py`, `checks.py`):

1. **Link mining**: item-row link fields, header links and payment references become
   **Intel Doc Link** rows (source doc → target doc, kind, sub-types, both creations). A full run prunes links whose source
   or target was deleted or whose name now belongs to another document (other creation); cases skip such links too.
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

## Step cards (inside each step)

A cycle map says which documents follow which; the **step card** says what happens inside one step
(`stepcard/`, roadmap §4.8). Open it from the explorer: click a node, tab *Step card*.

![Step card for Purchase Order](../../docs/images/step-card.png)

| Section | What is listed | Read from |
|---|---|---|
| Who | lane and roles, permission rows (Custom DocPerm = Configured), active Workflow | DocPerm, Workflow |
| Fields to fill | each field with mandatory / mandatory-if / shown-if / default / fetched-from / read-only / permlevel; child-table columns that are mandatory, listed or changed; Property Setter changes `property: <on disk> → <on site>`; JS field rules (`toggle_reqd`, `set_df_property`, `toggle_display`, `toggle_enable`, `set_query`); link fields restricted by User Permissions; Accounting Dimensions; naming (series, Document Naming Rules) | DocType JSON of the owning app vs `frappe.get_meta`, Custom Field, Property Setter, JS, User Permission, Accounting Dimension |
| Rules that block | `frappe.throw`, `msgprint(raise_exception=…)`, `raise …Error(...)` with method, lifecycle events that reach it, nearest `if` (negated in an `else`) and message; Server Script throws; JS `frappe.throw` | controller class + bases in the same app, `override_doctype_class`, `doc_events` handlers, Server Scripts, form JS / Client Scripts |
| Buttons to next step | `add_custom_button(label, handler, group)`, followed into same-file functions to the `open_mapped_doc` / `frappe.call` method or `new_doc` DocType, linked to the Intel Transition with that method; documents created by code or Server Scripts | form JS, `doctype_js` hooks, Client Scripts, Code transitions |
| Notifications & assignments | Notification (event, condition, recipients), Assignment Rule, Auto Repeat, Webhook (host only) | DB |
| Print | Print Formats, the default one | Print Format, Property Setter |
| Customisations | every non-Standard item in one list | all of the above |

- **Tags:** *Standard* = shipped by a standard app (Intel Settings › Standard Apps); *Configured* = a record made on this
  site (user-made Custom Field / Property Setter, scripts, Notification, Workflow, …; a field an Accounting Dimension made
  and a setter a settings screen made count as Configured, `via <screen>`); *Custom* = code or fixtures of a
  non-standard app. Custom Fields and Property Setters are attributed by who declares them (`stepcard/declared.py`
  parses every app's `create_custom_fields` / `make_property_setter` literals and fixtures); a system-generated one no
  app declares reads *Configured (unattributed)*. Each item names its source: `app/file:line` or
  `<DocType> <record> · modified <date>`.
- **Hooks and scripts:** every hook that touches the DocType, by declaring app (`doc_events` incl. `"*"`, override /
  extend class, permission hooks, list / tree JS, whitelisted-method overrides — the affected button says "overridden
  by <app>"); Server Scripts of every type that concern it; disabled scripts, notifications, assignment rules and
  webhooks are listed and flagged.
- **Who sees what:** the API needs the DocType in the cycle and read permission on it; only Intel Consultant / System
  Manager see site-script conditions, assignment users and webhook hosts — others get a redacted card.
- **Low noise:** by default only Configured / Custom items and mandatory fields show; *Show standard* lists the rest.
  A sub-type or status node (`Stock Entry·Manufacture`) shows its DocType's card; items whose condition names only a
  sibling value are hidden.
- **Parsing:** Python with `ast`, JavaScript with acorn in a `node` subprocess (`stepcard/js_scan.cjs`, acorn from
  `frontend/node_modules`, else Frappe's). Nothing is imported or run. Without node or acorn the card says "JavaScript
  not read". node is looked up in `flowlane_node_path` (site config), PATH, /usr/bin, /usr/local/bin, nvm (newest) and
  the bench's `node_modules/.bin` — set the site config key on benches whose workers run without the nvm PATH; a binary
  is used only if it really is node (name and `--version`). Server Scripts are listed even when disabled (record or bench); the card flags them.
- **Storage:** computed on demand and cached in Redis per DocType under a stamp (config records' count and last change,
  code file times, installed / standard apps, the Server Script switch, last extractor run; files the build read are
  re-checked on read); the extractor does no card work. API: `flowlane.intel.api.stepcard.get_step_card`.
- **Signed packs:** new snapshots (`schema: 2`) freeze each step's low-noise, redacted card, built fresh (`step_cards`;
  no dates, line numbers, user counts or script code; script lists and notes included; hidden conditions keep a
  `condition_digest`, keyed per site, so changing one re-signs the lane). A card that cannot be built stops the submit; a card whose
  JavaScript could not be read is frozen only with the consultant's reason, shown on the pack page. Packs signed before keep their snapshot and hash; the pack page lists frozen cards and what changed
  per step; the first card pack says why every lane re-signs.
- **Not read (yet):** CRM's `CRM Form Script` and Vue UI, rules reached only through other apps' base classes, buttons
  whose handler lives in another JS file (ERPNext's shared transaction controller).
- **Demo:** `demo/stepcard_demo.py` (`setup` / `teardown`) adds user-made Purchase Order customisations: Custom Fields
  `custom_capex` / `custom_budget_code`, Property Setter `schedule_date.reqd 0 → 1`, Client Script (Goods Receipt Note
  button, budget code `toggle_reqd`, project `set_query`), Server Script (capex budget check, ToDo; saved disabled,
  since an enabled one breaks every PO save on a bench without server scripts), Notification,
  Assignment Rule, Print Format. All inert for existing documents and governance.

## Requirement register and two-step sign-off (Plan 11)

The register is the core of the OneBook Requirement & Solution Standard
(`docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md`): one requirement model per client and cycle,
with documents generated from it (`register/`, roadmap §4.9). Open it from a design: *Register*, *Client view*,
*Builder view*.

![Requirement register](../../docs/images/register.png)
![Gap element form with the proposed fix type](../../docs/images/gifs/register-fix-type.gif)

- **Model.** `Intel Requirement` (story, step, MoSCoW, disposition Fit / Config / Gap / Parked / Rejected, class,
  business reason, solution note) holds gap elements: `Intel Gap` rows with a `requirement` (fix type, tier, size,
  needs, proposal and its basis, senior approval, design notes). Rows from before the register are `legacy` elements of
  migrated requirements (`register/migrate.py`, patch `intel_register_migrate_gaps`); their acceptance text is kept.
- **IDs.** Requirement `<CLIENT>-<CYCLE>-R<nnn>` (client code per company in Intel Settings › Client Codes, 2–8
  capitals, `STD` reserved, locked once used); element `<req>-G<n>`. Never reused: a requirement is Rejected with a
  reason, an element is Withdrawn. A clone re-IDs under the target company's code.
- **Step codes.** `<CYCLE>.<subprocess>.<step>` from `catalog/seed/step_codes.json` (Intel Catalog Step): one
  subprocess per member DocType in catalogue order, `.01` the plain node, then sub-types, then statuses. The seed is
  append-only (retired codes are kept). Client-specific nodes get `.91+`, an unknown DocType subprocess `91+`, the
  start node `<CYCLE>.00.00`, manual steps `<CYCLE>.99.<nn>`. Design steps carry `intel_step_code`.
- **Fix types.** The 18 codes of standard §4 live in `register/fixtypes.py` (tier and size range per code). The
  consultant ticks business *needs* and step-card *evidence*; Process Intel proposes the highest-tier code (ties: table
  order) with its basis and a split hint; the consultant picks; an *Intel Senior Consultant* approves or returns each
  element. T3 needs a Must requirement and a named business reason, checked at approval and at stage-B submit.
  Approval fields are server-set: only Approve / Return changes them (forms, REST and the classic gap API cannot);
  IDs, the requirement link and the legacy flag never change once set.
  Changing fix type, tier, size or reason resets the approval. Warnings (never blocks): ISO 29148 checklist on the
  story, disposition vs fix types, Must above 60 % of effort.
- **Draft from site.** `draft_from_site` turns each step's non-Standard step-card items into unsaved Config / Gap
  proposals, one per step and need; nothing is saved until the consultant adds one.
- **Two-step sign-off.** Snapshot schema 3 is staged (`signoff/stages.py`). Stage A = scope, standard flow, rules,
  roles, step cards, step codes and business context (sections 0–6), signed before the conference-room pilot.
  Stage B = the register (requirements and their live elements as the client signs them: no design notes, needs or
  approval), signed after it on top of the current signed A (`base_hash`); B is blocked while A changed since signing,
  an open requirement has no element, an element has no fix type or approval, or a T3 rule fails. Packs signed before
  are stage *Full* and keep their snapshot and hash; schema 1/2 rebuilds read only legacy gaps.
  A B is approved only while its A is current; signing a new A withdraws open B packs and supersedes signed ones on
  the older A. Row shapes are versioned too (`snapshot.ROW_SINCE`), so a later row field never changes a stored hash.
- **Governance** measures documents against *Full* and *A* packs only (`stages.GOVERNED_STAGES`): cases, home cards,
  pack versions and known lanes ignore B. Full and A version and supersede together; B has its own versions.
- **Views.** `register/document.py` builds sections 0–15 (`register/sections.py`); every section now has a builder
  (§5 and §9–11 in `catalog/doc_sections.py`, §12, §13 and §15 in `acceptance/doc_sections.py`), and a section without
  one would render "Not in scope of this version". Client view = 0–7 and 9–13 (§8 is the one-line solution note in
  §7); builder view = all, adding §8 solution design per element (needs, proposal basis, approval, design notes, touch
  points from the step card), §14 decision log and §15 traceability; UAT view = 12–13; audit view = 15. The client
  view is pinned to signed snapshots with `?pack=<A or B pack>`; without it, it is a live draft marked "Draft — not
  signed". Client PDF: `download_document_pdf` (POST). The builder and audit views are never pinned or signed.
  ![Client view §7 and builder view §8](../../docs/images/client-vs-builder.png)
  The client view's step cards are business lines (fields to fill, blocking rules, buttons, notifications, prints,
  tagged Standard / Configured / Custom); a pinned pack that is not Signed / Superseded reads as a draft (PDF
  watermark). All register endpoints apply the same Company User Permission scoping as packs.
- **Demo:** `demo/register_demo.py` (`setup` / `teardown`): client codes DTC / DRC, senior consultant Nisha, Trading P2P
  (12 requirements + the 2 migrated ones, business context, 2 decisions) and O2C (8), Retail O2C (3); Trading P2P and O2C
  signed A then B (effective now: home cards show the new A, which has no cases yet). The acceptance and catalog demos
  re-sign them later (schema 4, then 5).

## Acceptance tests, UAT and traceability (Plan 12)

Standard §5–§6 and document sections 12, 13 and 15 (`acceptance/`, roadmap §4.10). Open from a design: *Tests*,
*UAT*, *Audit*; the register shows each requirement's test count and *Add test*.

![Acceptance tests](../../docs/images/acceptance-tests.png)
![UAT run, then the audit view](../../docs/images/gifs/uat-to-audit.gif)

- **Tests.** `Intel Acceptance Test`: kind Standard / Requirement / Gap / Negative, status Draft / Ready / Retired
  (never deleted), a Gherkin scenario checked and stored in canonical form (`acceptance/gherkin.py`; a Then that says
  "blocked", "cannot", "is not allowed", or kind Negative, marks it negative), test data and an expected document chain (builder-only). IDs:
  `<CLIENT>-<CYCLE>-T<req seq><letter>`; standard instances keep their library ID.
- **Library.** `Intel Standard Test` per cycle (`STD-<CYCLE>-T-nn`): a happy path per variant and negatives from
  blocking rules, drafted by `acceptance/library.py` (`seed_drafts`), curated rows kept. *Adopt standard tests* renders
  them with the design's values (`[ref]` where a value is missing).
- **Build artefacts.** Tag a customisation with the gap element ID (`DTC-P2P-R005-G1`) in its description / script /
  name, or in a comment inside the custom-app function; *Scan for tags* links them. Anything else is linked by hand
  (Property Setter, Custom DocPerm, a commit, "Other"). Customisations of the design's steps that no artefact covers are
  listed as **Undocumented** (information, not a fault) with one-click link suggestions.
- **UAT.** `Intel UAT Run` (`<CLIENT>-<CYCLE>-UAT<n>`): window, environment, business owner (an Intel Approver),
  entry / exit criteria (automatic ones evaluated live), one result row per Ready test with its tester. Only the tester
  records a result; Fail / Blocked need a defect reference and severity. An open P3 / P4 failure or a Blocked test
  needs an exception the business owner accepts (P1 / P2 never). *Evidence* (builder roles) lists mined cases of the
  test's expected chain created by the tester in the window (advisory). A run starts and signs only on the current
  signed B. The business owner (a client approver, never a consultant or a tester) signs once the exit criteria hold;
  the hash binds the run, its A and B, every row (with its evidence text) and the manual criteria, and is re-checked
  on every read ("results changed after sign-off") and by `demo.verify.verify()`; `hash_version` names the formula
  (empty = v1, signed before the evidence was hashed). Administrator is never the business owner. *Reopen* clears a
  signature with a reason; the full cleared hash, who and why are appended to the server-only `reopen_log`. Testers
  may hold consultant roles (named explicitly, R119).
- **Sign-off.** Snapshot schema 4: stage B carries the Ready tests (no expected chain). B is blocked while a Must
  requirement or a live gap element has no Ready test. Older packs rebuild at their own schema.
- **Audit.** `get_completeness` / `get_trace` / `download_trace_csv`: Must without a test, element without a test,
  element without an artefact, Undocumented, test without a result in the latest run, T3 without approval; one trace
  row per step / requirement / element / test with artefacts, latest result and the A, B and UAT versions.
- **Demo:** `demo/acceptance_demo.py` (`setup` / `teardown`), after `register_demo`: Trading P2P and O2C tests (library
  + Gherkin, negatives for the capex check), tags and links, B re-signed at schema 4, DTC-P2P-UAT1 signed (DEF-101 P2
  failed then passed, a P3 accepted with an exception note, mined evidence), DTC-O2C-UAT1 in progress (2 not run).
  Undocumented on purpose: Assignment Rule "Capex PO review" and the PO override hook. Setup refuses, before it
  changes anything, when a demo design changed since the demo last signed it or its latest signed pack is not the
  demo's ("design changed since demo signed it: ...; re-run with force_resign=True"): review and sign the edits in the
  UI, or run `setup(force_resign=True)` to let the demo sign them. Teardown deletes exactly what setup recorded in its
  manifest, and only while each record still looks like the demo's; the G-ID tags, Priya's Intel Approver role and
  every pack stay. A deleted demo run frees its run ID: the next setup signs a new run under the same ID with another
  hash (R116, R122).

## OneBook standard catalog and inventories (Plan 13)

Document sections 5, 9, 10 and 11 (`catalog/onebook.py`, `catalog/settings.py`, `register/inventories.py`,
`catalog/doc_sections.py`; roadmap §4.11). Open from a design (or the register): *Catalog & inventories*, tabs
Settings · Reports & prints · Integrations · Data migration (`?tab=outputs|integrations|migration`).

![Catalog & inventories tabs](../../docs/images/gifs/catalog-inventories.gif)

- **Catalog.** Seed JSON in `catalog/seed/onebook/` per ERPNext major (`catalog.json`: version 16.1, ERPNext 16, cycles
  P2P and O2C). Loaded by `migrate` (`ensure_onebook_catalog`): `Intel Catalog Version`, curated variant columns
  (recommendation Recommended / Supported / Discouraged, when to use, typical settings), the settings inventory, the
  curated standard tests and the migration entities. A site on another ERPNext major loads nothing and says why. Each
  design records the catalog version it was built on (`Flowlane Process Map.intel_catalog_version`, a protected field set
  at generate and copied on clone); stage A signs that, so a later catalog release does not stale a signed design. A
  catalog load never stamps a design: existing designs were stamped once by the patch `intel_catalog_version_backfill`.
  A design made while no catalog matches the site records `none:<major>`; it shows and its stage A signs "no catalog for
  ERPNext <major>" and stays non-curated ("Built before OneBook catalog …") even after a matching catalog loads.
  Cycles outside the catalog show "not curated".
- **Load notes.** What the last catalog load skipped is kept in Intel Settings `catalog_notes` and shown to builders on
  the catalog page until a clean load replaces it. A curated standard-test ID that collides with another test on the
  site holds back the whole cycle (nothing written or retired); a loader that fails is rolled back and noted while the
  other loaders still run.
- **Settings (§5).** `Intel Setting Item` (`<cycle>:<Settings DocType>.<field>`, checked against the site meta at load)
  and `Intel Setting Choice`: the client's value, the OneBook recommendation frozen when the choice is made, a reason
  (required when the choice differs), client confirmed. A settings field is a Single, so it holds one value per company:
  a choice is kept **per company + field**, shared by every cycle that lists the field (the page says "One value for the
  company: shared with O2C"), and a second row for the same company and field is refused. Each pack signs the shared
  choice under its own cycle's item key, so the snapshot row format is unchanged. Older per-design rows were given a
  company by the patch `intel_shared_setting_choices`, which folded identical ones; rows that disagree are a
  **conflict** that blocks stage A until a consultant picks one with *Keep this for every cycle*
  (`resolve_setting_conflict(map, keep)`; it first asks for confirmation, naming the other designs whose signed A will go
  stale; the other rows are deleted, their reasons stay in the packs that signed them). Archived designs never cause a
  conflict.
  Clone copies the source's shown choices and skips fields the target company has already decided. The page also shows
  the value the site has now and where it comes from (builder-side, never signed, not sent to read-only roles) and which
  paths a gate setting opens or closes.

  ![Settings shared with O2C](../../docs/images/settings-inventory.png)
- **Reports, prints, notifications (§9).** AUTO inventory of the design's step DocTypes (reports by `ref_doctype`, print
  formats and notifications from the step card, dashboard charts) with Standard / Configured / Custom chips;
  `Intel Output Item` records Use / Not used / New / Change; New and Change need a requirement. *Keep the standard ones*
  marks every standard output Use. The client view of §9 lists New / Change / Not used outputs in full and collapses
  the standard outputs kept as delivered into a count per type ("35 reports, 23 print formats, 2 dashboards").

  ![O2C client view §9–11](../../docs/images/o2c-client-outputs.png)
- **Integrations (§10).** `Intel Integration` (`<CLIENT>-<CYCLE>-Inn`, never deleted: drop it): direction, system,
  trigger, payload, frequency, error handling, owner, status. Webhooks on the step DocTypes are offered as a prefill in
  business words: system "External system (webhook)" (the consultant renames it) and trigger "When a <DocType> is
  submitted". The webhook's host goes to `source_host`, set by the server from `source_ref`: builder-only, never signed,
  never in the client document. `source_ref`, `source_host` and `owner_user` are permlevel 1 (Intel Consultant, Intel
  Senior Consultant, System Manager), so read-only roles can't see them through desk or REST either. The host is read
  once when the row is recorded; a renamed or deleted webhook never blocks editing or dropping the row. A row linked to a requirement
  without an I1 / I2 / M1 gap element shows a warning.
- **Data migration (§11).** `Intel Migration Entity` per design, drafted from the catalog (P2P: supplier groups to opening
  purchase invoices; O2C: customer groups to opening sales invoices): source, volume, cleansing owner, cut-off, checks,
  method D1 (import as is) / D2 (transform first, needs a requirement). Each entity carries its import columns derived
  from the site meta (mandatory, then links, then the rest; Data Import's header labels) and a CSV header download
  (`download_migration_template(map, doctype)`: builder roles only, for an entity of that design). Read-only roles see
  the column counts, not the column names.
- **Sign-off.** Snapshot schema 5: stage A adds `catalog` and `settings`, stage B adds `outputs`, `integrations` and
  `migration` (business fields only; templates, origins and current values stay builder-side), all on the Overall lane.
  Older packs rebuild at their own schema.
- **Requirements.** *New output / integration / migration* on the register starts a requirement worded for the gap it
  usually becomes (C6 / C7, I1 / I2, D2).
- **Demo:** `demo/catalog_demo.py` (`setup` / `teardown`), after `acceptance_demo`: Trading P2P and O2C choices confirmed
  with three reasoned deviations (over-receipt 5 %; no sales order and no delivery note for counter sales), standard
  outputs kept plus the capex PO print and a capex spend report (New), DTC-P2P-I01 supplier portal, DTC-O2C-I01
  e-invoice, DTC-O2C-I02 bank statement, migration volumes with a 2027-03-31 cut-off; A and B re-signed at schema 5.
  Shared settings: the demo keeps Trading's P2P rows (over-receipt 5 %, strict 3-way match), which re-signed Trading
  O2C A and B (v1.3). Retail P2P / O2C get drafted choices only. The demo edits or confirms only rows in its manifest;
  `force_resign=True` re-signs A and B even when current, and setup always refuses when a Trading design's latest
  signed pack is not demo-signed. Otherwise the same refusal rule and manifest teardown as the acceptance demo.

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

**CRM demo:** `demo/chains_crm.py`, `demo/generate_crm.py`: 80 leads and 50 deals per company over Jun–Nov 2026 with
back-dated status logs; Sana owns Trading's, Rhea (default company Demo Retail Co) Retail's. Planted: Trading deals
jumping to Won and stage moves by Mohan (Manufacturing lane); Retail leads converted before qualifying and re-opened
deals. About 60 % of won deals hand over a submitted Quotation (never a Sales Order, so O2C is unchanged).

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
| `status.py` | Status-based steps (E3): log spec, status records, walks |
| `design/` | To-Be design generation, regeneration, cloning, write guard |
| `signoff/` | Canonical snapshot, stages A/B, hashes, diff, signed pack, PDF, SVG sanitiser |
| `govern/` | Capture, back-fill, link mining, cases, checks, stats, audit report (governance on hold) |
| `stepcard/` | Step cards: field diff, Python / JS rules, site configuration, cache, frozen cards |
| `register/` | Requirement register: IDs, step codes, fix types, approval, migration, document sections and views |
| `catalog/onebook.py`, `catalog/settings.py` | OneBook standard catalog (versioned seed), settings inventory and choices |
| `register/inventories.py` | Outputs, integrations and data-migration inventories (§9–11) |
| `acceptance/` | Gherkin tests, standard test library, build artefacts, UAT runs, completeness, traceability (§12, 13, 15) |
| `api/` | Whitelisted endpoints for the `/flowlane/intel` pages |
| `demo/` | Demo-data generator, ground truth and `verify()` |

## Tests

Backend tests sit next to each package (`test_*.py`). Tests never run DDL: a Custom Field or DocType insert / save, or
`create_custom_field(s)`, commits on MariaDB and leaves columns on the shared site if a run is killed. A test that needs
a user-made Custom Field writes the row only with `design.testing.custom_field_row` (no column, rolled back).
`test_no_ddl.py` checks every test module in the app (AST) and fails on a DDL call: Custom Field / DocType inserts,
`sql_ddl` / `add_column` / `add_index`, raw `alter`/`create`/`drop` SQL, `delete_doc("DocType")`, and Property Setters
on `fieldtype` or `length`.

Design docs: `docs/superpowers/specs/2026-11-27-process-intel-design.md`,
`docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md` (as built, rulings and open points per plan) and
`docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md` (the method).
