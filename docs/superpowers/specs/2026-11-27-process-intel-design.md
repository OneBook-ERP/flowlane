# Flowlane Process Intel — Design

Status: draft for review · 2026-11-27 · app `flowlane` (branch `version-16`), bench `onebook-bench`
Mockups (reference, not spec): https://claude.ai/artifact/9Z3ymU4ePbLqow39NRoysr

---

## 1. Intent — why this exists

Two problems, one artifact.

1. **Requirements nobody reads (internal + customer).** AI now produces 50–100 page requirement
   documents in minutes. Nobody on either side has time to review them, so sign-off is skipped or
   blind and the build starts from noise. We want the requirement reduced to the *signal*:
   **standard ERPNext flow + only where this client deviates + who does what**, small enough that the
   customer and our team actually understand and sign it.
2. **No proof after go-live (customer).** Once delivered, the customer cannot prove the organisation
   runs the way they decided. This hurts most under audit / legal scrutiny and in last-mile disputes.
   They need **process governance**: evidence the signed process is followed, and where it isn't.

The **Signed Process Pack** — a versioned, signed map plus a short list of rules, roles, gaps and
out-of-scope items — **replaces the requirements document** (decided). The same pack is the yardstick
that governance measures against after go-live.

Success looks like: a client signs a P2P pack in one meeting; our team builds from the gap register
alone; after go-live the client exports an audit pack showing conformance % and every justified or
unjustified exception.

## 2. Goals, non-goals, anti-goals

**Goals (v1)**
- G1. Click a cycle (P2P, then O2C) and see **every standard ERPNext path** for it, built from the
  site's real code and config, with role swimlanes.
- G2. Consultant designs the client's To-Be by picking variants and tagging gaps, rules, roles,
  integrations and out-of-scope items. Default view shows **differences only**.
- G3. Customer signs the pack (per lane + overall). Versioned; changes re-signed only where changed.
- G4. After go-live: capture events, mine document links, measure conformance against the signed
  pack in force — **paths, roles and approvals** (decided) — per **Company** (decided), keep an
  exception register with justifications, export an audit pack.

**Non-goals (v1)**
- Generating real config (Workflow / Custom Field / Print Format fixtures) from the map. Planned
  later (§11), not v1.
- Translating arbitrary Python (Server Scripts, mapper `condition` lambdas) into plain language.
  Shown as "custom rule exists here → file:line".
- Ingesting existing AI requirement documents (option C from brainstorming). Later accelerator.
- Collector/central split (deployment option B). Later; v1 runs on the client site (option A).
- Legal e-signature (DSC / Aadhaar). v1 sign-off is a recorded approval with content hash.
- Cycles beyond P2P and O2C.

**Anti-goals (failure even if it works)**
- Becoming another long-document generator. The PDF pack must stay short (target 4–8 pages/cycle).
- A diagram that needs a manual. A client must read their map in ≤ 5 minutes.
- Silent changes: nothing re-generated, re-mapped or re-measured without a reviewable diff.
- Measuring against a draft. Governance only ever uses a signed version.

## 3. Constraints

- Frappe / ERPNext **v16**; lives **inside the Flowlane app as a new module `Flowlane Intel`**
  (folder `flowlane/intel/`, DocTypes prefixed `Intel`). Keep it self-contained so a later split
  (option B) is an extraction, not a rewrite.
- **Flowlane's existing UI and logic impose no limits** (user decision). Intel has its own routes,
  pages, store and renderer. Flowlane DocTypes may be **extended** (new fields) where the hybrid model
  needs it; existing Flowlane behaviour must not regress.
- Runs on the **client's site** (option A). **Design, sign-off and governance all happen on that same
  site** in v1; no pack export/import between sites (our call — moving packs across sites needs
  fingerprint reconciliation and is deferred with option B). If a client designs on a UAT copy, the
  pack is re-frozen on production. Event capture defaults **off** (Flowlane is also installed on our
  consulting site `onebook.localhost`).
- Development and demo on a **new site** on onebook-bench (working name `intel.localhost`) with
  generated data. Never test on `onebook.localhost`.
- Mining reads snapshot tables, never raw transactions on page load.
- Per-user behaviour is sensitive → explicit roles and visibility rules (§8.6).

## 4. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | Generate straight into Flowlane Process Map / Map Step and edit with existing editors | Max reuse; machine meaning lost on edit; upgrades clash with manual edits; mining must guess |
| B | Separate Intel model + screens, Flowlane maps unrelated | Exact semantics; duplicate drawing surfaces; two places to model a process |
| **C** | **Hybrid (picked):** machine truth in Intel tables; the To-Be map *is* a Flowlane Process Map whose steps/connections carry links to Intel transitions & variants; signed pack = frozen snapshot | One place to model; exact links for mining; re-extraction becomes a diff. Cost: link fields + a careful regenerate/merge rule |

User refinement on C: Intel is **not bound to Flowlane's UI or layout engine** — new pages and a new
renderer are expected. The Flowlane Process Map stays the storage of the To-Be, so the map is also
visible (read-only-ish) in classic Flowlane views.

## 5. Architecture

```
① Extractor ──► ② Catalogue ──► ③ Designer ──► ④ Sign-off ──► ⑤ Governance
 code + config    named variants   To-Be map +      Signed Pack     capture, links,
 → Intel          per cycle        gaps/rules/      (snapshot,      mining, conformance,
 Transition                        roles/scope      hash, signers)  exceptions, audit pack
```

Backend: `flowlane/intel/{extract,catalog,design,signoff,govern,demo}/` + `flowlane/intel/api/*.py`
(whitelisted). Frontend: `frontend/src/intel/` (own pages, store, diagram, components), mounted under
the existing SPA base `/flowlane` at `/flowlane/intel/...`.

## 6. Data model

Field lists are the decided shape; exact fieldnames/labels are the builder's call unless stated.

### 6.1 Machine truth (extractor output)

**Intel Extractor Run** — `started_on`, `finished_on`, `apps_scanned` (JSON), `counts` (JSON),
`diff_summary` (JSON: added/removed/changed transition fingerprints vs previous run), `status`.

**Intel Transition** — one row per distinct from→to path the code allows.
- `from_doctype`, `to_doctype` (Link DocType). `from_doctype` may be the virtual `__new__` (created
  without a source) — represent as a Select/Data sentinel, not a DocType link.
- `kind`: Mapper / Dashboard / Link Field / Payment Reference / Return / Import / Manual.
- `method` (dotted path), `app`, `source_file`, `source_line`.
- `link_child_doctype`, `link_field` — where the miner finds the upstream reference
  (e.g. `Purchase Receipt Item.purchase_order`). For header-level links, child = parent doctype.
- `requires_submitted` (Check), `partial_allowed` (Check — from item `condition` mentioning qty),
  `condition_text` (raw source excerpt), `is_dynamic` (source doctype not a literal → needs review).
- `fingerprint` = sha1(`from|to|kind|method`) — **stable identity** across runs; everything else links
  by fingerprint-backed Link to this DocType (name = fingerprint).
- `active` (false when a later run no longer finds it; never hard-deleted).

**Intel Link Spec** (curated, seeded) — links the extractor cannot infer from mappers:
Payment Entry Reference (`reference_doctype`/`reference_name`), `return_against`, `amended_from`,
Journal Entry Account references. Each row: child doctype, doctype field, name field, kind, cycle.

### 6.2 Catalogue (curated knowledge, seeded as fixtures, editable)

**Intel Cycle** — `cycle_name` (P2P, O2C), `title`, `anchor_doctype` (P2P = Purchase Order,
O2C = Sales Order), child **Intel Cycle Member** (`doctype`, `default_lane_hint`, `is_start`,
`is_end`).

**Intel Variant** — a named, meaningful path. `cycle`, `variant_name` ("Make-to-order: SO → PO",
"Skip receipt: PO → PI", "Advance payment against PO"), `plain_description`, `is_default`
(the standard path; anything not default is a *deviation* when selected), child
**Intel Variant Step** (`sequence`, `transition` Link Intel Transition). Seed P2P with ~15–25 and O2C
with ~12–20 variants. A variant whose transition is inactive on this site shows as "not available
on this version".

**Intel Setting Gate** — `settings_doctype`, `fieldname`, `value`, `effect` (Opens / Blocks),
`transition`, `plain_label`. Seeded list (≈6–10): `Buying Settings.po_required`, `.pr_required`,
`Selling Settings.so_required`, `.dn_required`, maintain-same-rate, etc.

**Intel Phrase** — `pattern` (exact or simple regex), `plain_text`. Turns `status_map` conditions and
common expressions (`per_received < 100`) into plain language. Fallback: show raw.

### 6.3 Hybrid link into Flowlane (new fields on existing DocTypes)

**Flowlane Map Step** (+): `intel_state` (Select: Standard / Configured / Gap / Manual; blank = not an
Intel map), `intel_managed` (Check — created by generation).
Node = one ERPNext DocType (existing `erpnext_doctype`) or a manual/off-system step.

**Flowlane Step Connection** (+): `intel_transition` (Link Intel Transition), `intel_variant`
(Link Intel Variant), `intel_state` (Standard / Deviation / Configured / Manual),
`intel_override` (Check — user structurally changed a managed connection).

**Flowlane Process Map** (+): `intel_cycle` (Link), `intel_role` (Select: blank / To-Be Design),
`intel_company` (Link Company, required for Intel maps). Only maps with `intel_role = To-Be Design`
appear in Intel. **Scope = (cycle, company)** (decided): each company may have its own To-Be map and
signed pack per cycle; a new company's map can be cloned from another company's.

### 6.4 Design detail (per To-Be map)

**Intel Gap** — `process_map`, `map_step` (Link), `gap_type` (Custom Field / Print Format /
Custom DocType / Workflow / Report / Notification / Integration / Other), `title`,
`acceptance_test` (one line, required), `status` (Open / Built / Verified), `owner`,
`verified_by`, `verified_on`, `evidence` (e.g. created Custom Field name / Print Format name).

**Intel Rule** — `process_map`, `map_step`, `rule_type` (Approval / Setting / Validation / Other),
`plain_text`, `source` (Workflow / Setting / Custom / Consultant), `source_ref`.

**Intel Role Matrix Row** (child of Process Map or own DocType) — `lane_role`, `doctype`,
`action` (Create / Approve / Submit / Cancel), `frappe_roles` (from DocPerm suggestion), `users`.

**Intel Scope Item** — `process_map`, `kind` (Out of scope / Assumption), `text`.

**Intel Integration** — modelled as Map Steps in an "Other systems" lane with `intel_state = Manual`
plus an optional Intel Import Source link (§6.6).

### 6.5 Sign-off

**Intel Signed Pack** — `process_map`, `cycle`, `company`, `effective_from`, `version` (1.0, 1.1, 2.0), `status`
(Draft / In Review / Signed / Superseded), `snapshot` (Long Text canonical JSON of: steps,
connections with transition fingerprints, lanes, rules, role matrix, gaps, scope, settings gates),
`content_hash` (sha256 of canonical snapshot), `lane_hashes` (JSON lane → sha256 of that lane's
slice), `previous_pack`, `change_summary` (JSON diff vs previous), `diagram_svg` (Long Text, frozen
at submit-for-review), `pdf` (Attach).
Child **Intel Signatory** — `scope` (lane_role or "Overall"), `user`, `full_name`, `designation`,
`status` (Pending / Approved / Rejected), `acted_on`, `comment`, `approved_hash`
(the content_hash they saw).

### 6.6 Governance

**Intel Settings** (Single) — `enable_event_capture` (default 0), `mining_schedule`, `approx_policy`,
`visibility_mode` (Analyst-all / Lane-masked).

**Intel User Lane** — `user`, `lane_role`, `valid_from`. Suggested from Frappe roles, confirmed once.

**Intel Event** — `ref_doctype`, `ref_name`, `event` (Created / Submitted / Cancelled / Amended /
State Changed / Manual / Imported), `ts`, `user`, `lane_role`, `ts_quality` (Exact / Approx),
`source` (System / Manual / Import), `note`, `workflow_state`. Indexed on (ref_doctype, ref_name),
(ts).

**Intel Doc Link** — `from_doctype`, `from_name`, `to_doctype`, `to_name`, `transition`
(fingerprint), `found_via` (link spec / transition). Unique on the 4-tuple + transition.

**Intel Import Source** — `title`, `target_doctype` (matched document), `match_field`,
`column_map` (JSON), `last_import`, counts. Rows import as Intel Event with `source = Import`.

**Intel Case** — one per anchor document per mining run window: `pack`, `company`, `anchor_doctype`,
`anchor_name`, `path_signature` (ordered transition fingerprints), `path_ok`, `roles_ok`,
`approvals_ok`, `conforms` (= all three), `deviations` (JSON), `first_ts`, `last_ts`.

**Intel Exception** — the register. `pack`, `company`, `case`, `exception_type`
(**Path / Role / Approval**), `transition` (Path), `expected` (Role: lane(s) allowed by the role
matrix; Approval: required approval rule / workflow transition), `actual`, `ref_doctype`, `ref_name`,
`user`, `lane_role`, `ts`, `status` (Unreviewed / Justified / Rejected / Accepted into design),
`justification`, `reviewed_by`, `reviewed_on`.

**Intel Edge Stat / Intel Node Stat** — snapshots per (pack, company, period bucket, from, to): `count`,
`median_hours`, `p90_hours`; per node: `count`, `waiting`, `rework_count`.

## 7. Logic

### 7.1 Extractor

Runs as a background job (button "Re-scan" + after_migrate when Intel is enabled). Steps:

1. **Mapper scan.** For every installed app, `ast.parse` each `.py`; find `get_mapped_doc(...)` calls.
   First arg literal → `from_doctype`; third arg dict → entry keyed by source gives `doctype`
   (target) and `validation.docstatus` (→ `requires_submitted`); child entries whose `field_map`
   maps `"parent"` → X give `link_child_doctype` (the child's target doctype) and `link_field = X`.
   Non-literal source → `is_dynamic = 1`, `from/to` blank, kept for review. Record enclosing function
   dotted path as `method`.
   Verified example: `erpnext/buying/doctype/purchase_order/purchase_order.py` `make_purchase_receipt`
   → PO → PR, `Purchase Receipt Item.purchase_order`, requires submitted.
2. **Dashboard scan.** For each Intel Cycle Member doctype, call its `*_dashboard.get_data()` if it
   exists; each listed doctype + `fieldname`/`non_standard_fieldnames` → `kind = Dashboard` candidate
   (dedupe against mappers by from/to).
3. **New-without-source.** For each cycle member that is creatable from Desk, add
   `__new__ → doctype` (kind Manual) so "direct PO / direct PI" are representable.
4. **Link specs.** Seeded Intel Link Spec rows become transitions of their kind (Payment Reference,
   Return, Amend).
5. **Diff** with the previous run by fingerprint; deactivate missing; write `diff_summary`.
6. **Site config read (not stored as transitions, read live by APIs):** DocPerm per member doctype
   (roles with create/submit/cancel), active Workflows (states, transitions, condition, allowed role),
   setting gate values, Custom Field / Property Setter / Server Script / Client Script counts,
   `frappe.get_hooks("doc_events")` entries, Print Formats per doctype, `status_map` from
   `erpnext.controllers.status_updater` (module dict; read eval strings, map via Intel Phrase).

### 7.2 Variant explorer (standard map for a cycle)

Graph = all **active** transitions whose both ends are cycle members (or `__new__`), plus stubs for
transitions leaving the cycle. Edge annotations: variants it belongs to, setting gates (open/blocked
on this site), requires-submitted, partial loop (`partial_allowed`), rework loop (every submittable
node gets cancel→amend). Nodes: workflow states as sub-states / decision diamonds from Workflow
conditions. Lanes: per node, the DocPerm role holding **submit** (else create); ties broken by
cycle member `default_lane_hint`. Consultant can rename/merge lanes into Flowlane Lane Roles.

### 7.3 Designer — generating and editing the To-Be

- **Hierarchy (our call):** on first use Intel ensures one Flowlane Client for the site (named after
  the default Company, editable), one Process per Intel Cycle ("Procure-to-Pay") and a Sub Process
  "To-Be Design" under it; generated maps attach there. Consultant may move them later.
- **Create:** pick cycle → pick variants (default variant pre-selected) → generate a Flowlane Process
  Map (`intel_role = To-Be Design`, `map_type = To-Be`): one Map Step per DocType node reached,
  one Step Connection per transition used, `intel_managed = 1`, links set, `intel_state` Standard
  (default variant) or Deviation (other variant). Lanes from §7.2 mapped to Lane Roles.
- **States per element:** Standard (ERPNext default path), Configured (already present on site:
  workflow exists, custom field exists…), Gap (an Intel Gap is attached and not Verified), Manual
  (no Intel link: off-system/manual step added by hand).
- **Differences-only view (default on):** Standard elements render muted and compressed; Deviation,
  Configured, Gap, Manual render emphasised. Header shows
  "Standard P2P + N deviations + M gaps + K rules + L role rules".
- **Editing:** descriptive fields always editable. Structural edits to a managed connection (re-route,
  delete) set `intel_override = 1`. Manual steps/connections are free.
- **Classic Flowlane editor (our call):** Intel maps (`intel_role = To-Be Design`) open **read-only**
  in the classic editor. Server guard: Flowlane's `save_steps` rejects writes to Intel maps; only Intel
  APIs mutate them. This keeps `intel_override` tracking trustworthy.
- **Regenerate / merge rule (hardest logic):** when the extractor or catalogue changes, compute a
  proposal list per To-Be map: transitions added to selected variants, transitions now inactive,
  changed link fields. Show as a reviewable diff; apply item by item. **Never** auto-delete; never
  touch Manual or overridden elements; inactive transitions on a managed connection flag the
  connection "no longer available on this version".

### 7.4 Sign-off

- **Signatories (our call):** client signatories are the client's own Desk users on the site with the
  Intel Approver role. Lane owners are **picked per pack** when submitting for review (defaulted from
  the previous version's signatories); no owner field on Lane Role.
- **Submit for review** freezes: canonical snapshot JSON (sorted keys, transition fingerprints, no
  timestamps), `content_hash`, per-lane `lane_hashes`, frozen `diagram_svg` (posted by the client
  renderer), signatory list (one per lane owner + one Overall). Map edits after freeze start a new
  Draft version, never mutate a pack in review.
- **Approve:** logged-in signatory approves; stores `approved_hash = content_hash`. Approval is valid
  only if hashes match. All approved → `Signed`; previous Signed → `Superseded`.
- **New version (1.1):** `change_summary` = structural diff vs previous Signed snapshot. Lanes whose
  `lane_hash` is unchanged **carry forward** approval automatically (marked carried); changed lanes
  and Overall must re-approve.
- **PDF pack:** server-rendered HTML → PDF (Frappe PDF util): cover (client, cycle, version, hash,
  signatories), map page (frozen SVG), rules, role matrix, gap register (with acceptance tests),
  integrations, out of scope, change summary (for ≥ 1.1). Target 4–8 pages.

### 7.5 Governance

- **Capture hook:** `doc_events["*"]` → `after_insert` (Created; Amended if `amended_from`),
  `on_submit`, `on_cancel`, `on_update` (State Changed when `workflow_state` changed). Early exit
  unless `enable_event_capture` and doctype ∈ any Intel Cycle Member set (cached). Insert Intel Event
  with exact `ts`, `user`, lane from Intel User Lane.
- **Backfill (one-off job):** for member doctypes, Created from `creation`; Submitted/Cancelled from
  `tabVersion` docstatus changes where present, else `modified` (`ts_quality = Approx`); Amended from
  `amended_from`.
- **Link mining (nightly, incremental by `modified`):** for each active transition with link spec,
  `SELECT parent, <link_field> FROM tab<child> WHERE <link_field> IS NOT NULL` (+ docstatus filter) →
  Intel Doc Link. Plus Link Spec kinds.
- **Cases & conformance:** per cycle, per anchor document (PO / SO) in the window, walk Doc Links
  upstream and downstream to collect transitions used → `path_signature`. Documents of member
  doctypes with no path to any anchor (e.g. direct PI) become their own case anchored at themselves.
  **Pack in force (our call):** each Signed pack gets `effective_from` = signing time; a case is
  measured against the pack in force when its anchor document was created, never re-measured when a
  newer version is signed. Exceptions marked "Accepted into design" stay in history under the old
  version. An audit export spanning two versions shows one section per version.
  Cases are grouped by the anchor document's `company`; each case uses its company's pack in force
  (no pack for that company → case marked "unmeasured", no exceptions). Three checks (decided):
  - **Path:** every used transition is in the pack snapshot. Each extra transition instance →
    Path exception.
  - **Role:** for every Created / Submitted / Cancelled event on a document in the case, the acting
    user's lane (Intel User Lane at event time) must be allowed for that (doctype, action) in the
    pack's role matrix. Mismatch → Role exception (expected lanes vs actual). Users with no lane →
    Role exception "unmapped user".
  - **Approval:** for each approval rule in the pack (Workflow-sourced rules carry the workflow
    transition and condition; e.g. "PO > 50,000 needs Purchase Manager"), documents meeting the
    condition must show the required workflow State Changed event by a user in the approving lane
    before submit. Missing, wrong-lane or after-submit → Approval exception. Conditions are evaluated
    only for rule shapes the pack stores in structured form (field, operator, value — taken from the
    Workflow transition condition when it is a simple comparison); complex Python conditions are
    flagged "approval rule not machine-checkable" in the pack at design time.
  `conforms` = path_ok and roles_ok and approvals_ok. Conformance % = fully compliant cases /
  measured cases, reported per company, with separate path / role / approval rates. One-to-many (one PO → many PRs) is fine: the
  set of transitions is what's checked, not a single trace.
- **Stats:** Edge/Node Stat per pack and period bucket; durations from Intel Event timestamps
  (upstream submit → downstream create), excluding Approx when the user filters "exact only".
- **Exception review:** Process Analyst marks Justified (with text) / Rejected / Accepted into design
  (creates a change-request note on the map for the next version; does not edit the signed pack).
- **Audit pack export:** period, pack version + hash, conformance %, exceptions with status and
  justification, data-quality line (exact vs approx, manual, imported).

## 8. UI

Own pages under `frontend/src/intel/`, routes under `/flowlane/intel`. Visual language from the
mockups; mockups are direction, not pixel spec.

1. **`/intel`** — home: cycles with pack status (Draft / In Review / Signed vN), conformance headline,
   stuck documents, data quality strip.
2. **`/intel/landscape`** — full ERP map: modules as zones (used vs installed-unused), key DocTypes,
   cross-module hand-offs from transitions; click a cycle → explorer.
3. **`/intel/cycle/:cycle`** — variant explorer: all standard paths, lanes from DocPerm, gates
   (Workflow diamonds, setting gates), loops (partial, rework), ⚑ custom-rule markers, filters
   (gates / loops / custom rules / blocked paths). Variant list beside the map; hover highlights a
   path. "Design from this" → designer.
4. **`/intel/doctype/:doctype`** — lifecycle (docstatus + Workflow states + `status_map` with plain
   language).
5. **`/intel/design/:map`** — designer: map (differences-only default), variant picker, tabs for
   Gaps / Rules / Roles / Integrations / Scope, regenerate-diff panel, "Submit for review".
6. **`/intel/pack/:pack`** — review & sign: read-only map + sections, per-lane approve buttons for
   signatories, version diff (added / removed / changed highlighted), PDF download.
7. **`/intel/govern/:pack`** — Actual / Compare views on the signed map (edge thickness = volume,
   labels = count · median wait, deviation colouring), side panel with document lists, exception
   register with review actions, audit pack export.
8. **`/intel/setup`** — capture toggle + backfill status, user → lane mapping, import sources,
   manual event entry, visibility mode.

**Renderer:** new SVG renderer in `frontend/src/intel/diagram/` using **elkjs** (layered layout,
ports, swimlanes via partitioning, loop edges). Pure layout function (graph JSON → positioned
nodes/edges) unit-tested like Flowlane's engine; Vue component draws. One layout computed from the
union graph per map so Configured / Actual / Compare never move boxes. Positions user-draggable and
persisted per map (reuse `manual_x/y` on Map Step for To-Be maps).

### 8.6 Roles & visibility

- **Intel Consultant** — extractor, catalogue, designer, submit for review.
- **Intel Approver** — signs packs (scoped by Signatory rows).
- **Process Analyst** — governance, all lanes, user names visible, exception review.
- **Lane Manager** — governance, all lanes' flow visible, user names masked outside own lane
  (`visibility_mode = Lane-masked`).
Existing Flowlane roles unaffected.

## 9. Demo site & data generator

- New site `intel.localhost` on onebook-bench (ERPNext + Flowlane), own port per bench convention,
  with **two companies** whose P2P designs differ (e.g. one requires PR, one allows PO → PI), plus
  planted role violations and approval bypasses.
- `flowlane/intel/demo/generate.py` (bench execute) creates masters and ~6 months of P2P + O2C
  documents with **planted distributions** recorded in a ground-truth JSON, e.g.
  P2P: 62% MR → PO, 21% SO → PO, 17% direct PO; 22% PO → PI without PR; 6% PI cancel/amend;
  O2C: 58% Quotation → SO, 9% SI before DN, 3% returns.
- Backdates `creation`/`modified` (`update_modified=False`) and writes Intel Events with planted
  timestamps so durations are meaningful.
- Ground truth doubles as the governance acceptance test (§10, P4).

## 10. Phases (each ends with exit criteria; tests per phase)

**P0 — Spikes & skeleton.** Create site; Intel module + roles + Settings; extractor spike prints the
real P2P/O2C transition list with link fields on this ERPNext; elkjs spike renders a hand-written
P2P graph with 4 lanes, a diamond and a loop. *Exit:* edge list reviewed by user; ELK lanes acceptable.

**P1 — Extractor + catalogue + explorer (P2P).** Intel Extractor Run / Transition / Link Spec /
Cycle / Variant / Setting Gate / Phrase; seed P2P catalogue; explorer + lifecycle pages.
*Exit:* clicking P2P shows MR start, make-to-order (SO → PO / MR), direct PO, skip-PR (PO → PI),
advance payment against PO, partial and rework loops, lanes from DocPerm, setting gates reflecting
`pr_required`; re-scan is idempotent (no duplicate transitions); unit tests for AST extraction on
fixture source files.

**P2 — Designer.** Flowlane field extensions + patch; generate To-Be from variants; Gap / Rule /
Role Matrix / Scope; differences-only view; regenerate-diff with the merge rule.
*Exit:* generate → edit → re-run extractor produces a correct proposal list; manual and overridden
elements untouched; classic Flowlane map editor still opens the map without errors.

**P3 — Sign-off.** Signed Pack snapshot/hash/lane hashes, signatories, approve flow, carry-forward,
version diff, PDF.
*Exit:* tampering with a frozen snapshot invalidates approvals (hash mismatch); a 1.1 that changes one
lane needs only that lane + Overall; PDF ≤ 8 pages for the demo P2P pack.

**P4 — Governance.** Capture hook, backfill, import source, manual events, link mining, cases,
conformance, exceptions, stats, Actual / Compare views, audit pack; demo generator.
*Exit:* on the demo site (two companies, each with its own signed P2P pack), mined distributions
match the planted ground truth within ±2 percentage points per company; planted role violations
(e.g. a Stores user submitting a PO) and approval bypasses (PO > 50,000 submitted without the
approval state) are each detected exactly; capture off → zero Intel Event writes; exception review round-trips; audit pack exports.

**P5 — O2C + landscape.** Seed O2C catalogue; landscape page; polish.
*Exit:* O2C explorer → design → sign → govern works end to end with no engine changes beyond config.

## 11. Later (explicitly not v1)

Config drafts from the map (Workflow, Assignment Rule / Notification, Custom Field fixtures, Print
Format stubs — reviewable, never auto-applied); AI-document ingestion into deviations; BPMN export;
"walk the path" animation; option B collector/central deployment; legal e-sign; more cycles.

## 12. Risks

- Catalogue curation effort (named variants, setting gates, phrases) is real manual work — budget
  for it in P1/P5.
- AST misses mappers built dynamically → `is_dynamic` review list; dashboard scan as cross-check.
- Historic timestamps approximate unless `track_changes` was on; forward capture fixes it.
- Event volume on large sites: Intel Event / Doc Link need indexes and incremental jobs.
- Payments against PO (advances) must be modelled as their own transition or PI looks unpaid.
- Regenerate/merge rule correctness is the highest-risk logic; test it hardest.

## 13. Left to the builder

Exact fieldnames, labels and naming series; child-table vs standalone for role matrix; ELK options;
job scheduling details; index choices; PDF template styling; component breakdown and store shape;
exact seed content wording (within the variant lists above); port number for the new site.
