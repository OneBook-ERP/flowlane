# Process Intel — Cycle catalogue & roadmap (design addendum)

Status: approved direction (user, 2026-11-28) · extends `2026-11-27-process-intel-design.md`
Order decided: **Manufacturing + Inventory → HRMS (Hire-to-Pay + Expense) → Frappe CRM (Lead → Deal → Quote) → others by client demand.**

## 1. Why this document

P2P and O2C are built end to end (explore → design → sign → govern). The engine is cycle-agnostic:
adding a cycle is mostly catalogue data. This addendum lists every standard business cycle in
ERPNext, HRMS and Frappe CRM, records what each needs beyond catalogue data, and fixes the order.

## 2. Full cycle catalogue

Status: ✅ built · ◐ partly covered by an existing cycle · — not started.

### ERPNext

| # | Cycle | Main flow | Status |
|---|---|---|---|
| 1 | Procure-to-Pay | MR → (RFQ → SQ) → PO → PR → PI → Payment Entry | ✅ |
| 2 | Order-to-Cash | (Lead → Opportunity →) Quotation → SO → DN → SI → Payment Entry | ✅ |
| 3 | Lead-to-Quote (ERPNext CRM) | Campaign → Lead → Opportunity → Quotation | ◐ (O2C "Lead-led") |
| 4 | Sales returns | DN return → Credit Note → refund PE | ◐ (return loop) |
| 5 | Purchase returns | PR return → Debit Note → refund PE | ◐ (return loop) |
| 6 | **Plan-to-Produce (Manufacturing)** | SO / MR → Production Plan → Work Order → Job Card → Stock Entry (transfer → manufacture) | **next** |
| 7 | Subcontracting | PO (subcontracted) → Subcontracting Order → Stock Entry (send) → Subcontracting Receipt → PI | — |
| 8 | **Inventory / internal stock** | MR (Transfer / Issue) → Stock Entry; Pick List → DN; Stock Reconciliation | **next** |
| 9 | Quality | Quality Inspection (PR / DN / Stock Entry) → Non Conformance → Quality Action | — |
| 10 | Drop-ship | SO → PO (delivered by supplier) → PI + SI | — |
| 11 | Inter-company | SO ↔ PO, SI ↔ PI across group companies | — |
| 12 | Landed cost | PR / PI → Landed Cost Voucher | — |
| 13 | Asset lifecycle | PR / PI → Asset → Movement → Depreciation → Repair → Disposal | — |
| 14 | Project-to-Invoice | Project → Task → Timesheet → SI | — |
| 15 | Service / support | Issue → Warranty Claim → Maintenance Visit; Maintenance Schedule | — |
| 16 | Subscription billing | Subscription → recurring SI → PE / Dunning | — |
| 17 | Point of Sale | POS Opening → POS Invoice → POS Closing → consolidated SI | — |
| 18 | Record-to-Report | JE → Bank / Payment Reconciliation → Exchange Revaluation → Period Closing | — |
| 19 | Budget control | Budget → checks on MR / PO / JE | — (rules, not a flow) |

### HRMS (`hrms` app)

| # | Cycle | Main flow | Status |
|---|---|---|---|
| 20 | Hire (Recruitment) | Staffing Plan → Job Requisition → Job Opening → Job Applicant → Interview → Job Offer → Employee | — |
| 21 | Onboarding | Employee Onboarding → tasks → active Employee | — |
| 22 | Attendance & leave | Shift Assignment → Checkin → Attendance; Leave Allocation → Leave Application | — |
| 23 | **Hire-to-Pay (Payroll)** | Salary Structure Assignment → Payroll Entry → Salary Slip → accrual JE → bank payment | ✅ |
| 24 | **Expense** | Employee Advance → PE; Expense Claim → approval → PE / JE | ✅ |
| 25 | Travel | Travel Request → Employee Advance → Expense Claim | — |
| 26 | Performance | Appraisal Cycle → Appraisal → Feedback → Promotion | — |
| 27 | Exit | Separation → Exit Interview → Full and Final Statement | — |
| 28 | Training | Training Program → Event → Result | — |
| 29 | Loans (`lending` app) | Loan Application → Loan → Disbursement → repayment via salary | — |

### Frappe CRM (`crm` app)

| # | Cycle | Main flow | Status |
|---|---|---|---|
| 30 | **Lead management** | CRM Lead → assignment → status flow → convert to Deal + Contact + Organization | ✅ (LEAD, §4.7) |
| 31 | **Deal pipeline** | CRM Deal Qualification → Demo → Proposal → Negotiation → Won / Lost (SLA) | ✅ (DEAL) |
| 32 | CRM → ERPNext | Deal Won → Customer + Quotation → joins O2C | ✅ (DEAL → Quotation stub; Customer not mapped) |

## 3. What each new cycle needs beyond catalogue data

Recipe per cycle: Intel Cycle (members + lane hints + anchor) → variants JSON → setting gates →
phrases → confirm extractor finds the transitions (add link specs where needed) → optional demo
generator + ground truth + verify → explorer/designer/sign-off/governance work unchanged.

Engine extensions discovered for the next cycles (verified against ERPNext v16 source):

- **E1 · Document sub-types as nodes.** Stock Entry's `purpose` (Material Transfer for
  Manufacture, Manufacture, Material Transfer, Material Issue, Material Receipt, Repack,
  Disassemble, …) and Material Request's `material_request_type` (Purchase, Material Transfer,
  Material Issue, Manufacture, …) are different business steps. A node becomes
  `(doctype, discriminator value)`; Intel Cycle members may declare a `discriminator_field` and
  allowed values. Affects: cycle graph node ids, variants steps, design steps, snapshot, link
  mining (target sub-type read from the doc), cases/checks (pair = (from node, to node, kind)),
  stats, UI labels ("Stock Entry · Manufacture"). P2P/O2C unaffected (no discriminator).
- **E2 · Header link specs.** Several manufacturing hand-offs are not `get_mapped_doc` calls:
  `work_order.make_stock_entry` builds the Stock Entry by hand; Work Order ← Production Plan,
  Job Card ← Work Order, Stock Entry ← Work Order are header Link fields
  (`work_order`, `production_plan`). New link-spec kind **Header Link** (target header field →
  source doctype), seeded per cycle; extractor adds them as transitions; miner reads them.
- **E3 · Status-based cycles (Frappe CRM only, step 3).** CRM Lead/Deal stages are status
  changes on one document; a cycle mode where nodes are `(doctype, status)` and transitions are
  status changes. Not needed for steps 1–2. Designed in §4.7: read from CRM's own status change log, not
  from Intel Events or Version diffs.
- **E4 · App install.** HRMS cycles require `hrms` on intel.localhost; CRM cycles require `crm`.

## 4. Step 1 — Manufacturing (Plan-to-Produce) and Inventory: design

### 4.1 Manufacturing (`MFG`)

- Members (lane hint): Sales Order (Sales, start, cross-cycle), Production Plan (Manufacturing,
  start), Material Request·Manufacture / ·Purchase (Stock), Work Order (Manufacturing, **anchor**),
  Job Card (Manufacturing), Stock Entry·Material Transfer for Manufacture (Stock),
  Stock Entry·Manufacture (Manufacturing), Stock Entry·Material Consumption for Manufacture
  (Manufacturing), Quality Inspection (Quality). BOM is a master marker, not a node.
- Variants: Standard (PP → WO → SE·Transfer → SE·Manufacture, default); With job cards
  (WO → Job Card → SE·Manufacture); Make-to-order (SO → WO); Plan from SO (SO → PP → WO);
  Direct WO (new → WO); Shortage request (PP → MR·Purchase, stub into P2P);
  Backflush without transfer (WO → SE·Manufacture, gate: Work Order `skip_transfer` /
  Manufacturing Settings); Separate consumption (WO → SE·Consumption → SE·Manufacture);
  Finished-goods QC (SE·Manufacture → QI); Disassemble (SE·Manufacture → SE·Disassemble);
  Cancel & amend.
- Setting gates: Manufacturing Settings `backflush_raw_materials_based_on`,
  `material_consumption`, Work Order default `skip_transfer`; Stock Settings QI requirements.
- Governance examples: WO manufactured without material transfer when not designed (path);
  SE·Manufacture by a non-Manufacturing lane (role); WO above a qty/value threshold without
  approval state (approval, if a Workflow exists).

### 4.2 Inventory (`INV`)

- Members: Material Request·Material Transfer / ·Material Issue (Stock, start),
  Stock Entry·Material Transfer / ·Material Issue / ·Material Receipt / ·Repack (Stock),
  Stock Entry·Material Transfer (in-transit send/receive), Pick List (Stock),
  Delivery Note (Warehouse, cross-cycle), Stock Reconciliation (Stock).
  Anchor: Stock Entry (inventory moves are often unrequested; MR-led chains anchor upstream).
- Variants: Requested transfer (MR·Transfer → SE·Transfer, default); Direct transfer
  (new → SE·Transfer); Requested issue (MR·Issue → SE·Issue); Direct issue (new → SE·Issue);
  In-transit transfer (MR·Transfer → SE·Transfer [to transit] → SE·Transfer [receive],
  `make_in_transit_stock_entry`, `make_stock_in_entry`); Direct receipt (new → SE·Receipt);
  Pick-list fulfilment (SO → Pick List → DN); Stock count (new → Stock Reconciliation);
  Repack (new → SE·Repack); Cancel & amend.
- Governance examples: direct transfers bypassing requests (path), issues by non-Stock lanes
  (role), stock reconciliations without approval (approval, if Workflow).

### 4.3 Demo data (both)

Extend the generator: manufacturing items with BOMs (+ operations/workstations for job-card
variant), ~80 Work Orders per company over the window with planted mix (e.g. Trading 70%
standard, 20% backflush-without-transfer (not designed → path), 10% direct WO; 3 SE·Manufacture
by a Purchase user → role), ~120 inventory moves (60% requested transfer, 25% direct transfer
(not designed for Retail), 10% issues, 5% reconciliations). Designs + signed packs per company;
ground truth + verify by names per cycle.

### 4.4 As built (deviations from §4.1–4.3, 2026-11-28)

- **No setting gates for MFG** (ruling R36): gates are doctype-pair level, so a Manufacturing
  Settings gate would mark every Work Order → Stock Entry edge. Needs sub-type-aware gates.
- **Backflush is not a Path exception** (ruling R37): the path check flags only *undesigned*
  transitions; a Work Order that skips the designed material transfer uses only designed pairs.
  Backflush is verified as a mined mix (56 / 16 / 8 in Trading). Detecting skipped steps needs a
  new "missing designed step" check — see backlog.
- **No in-transit variant** (ruling R34): Stock Entry → Stock Entry on the same sub-type would
  read as a loop. INV ships 9 variants.
- **Standard MFG path** is Production Plan → Work Order, Work Order → SE·Material Transfer for
  Manufacture, Work Order → SE·Manufacture (all Work Order header links; ERPNext stores no
  SE → SE link). "With job cards" = Job Card → SE·Material Transfer for Manufacture.
- **Role checks are per DocType** (ruling R32), not per sub-type.
- "Direct receipt" is in both INV designs (opening stock arrives as Material Receipts).

### 4.5 Backlog from step 1

- Missing-designed-step check (skipped transfer, skipped receipt) with its own exception type.
- Sub-type-aware setting gates.
- In-transit transfer as distinct sub-type nodes (send / receive).
- Per-sub-type role rows.

### 4.6 Step 2 as built — HRMS (Hire-to-Pay `HTP`, Expense `EXP`, 2026-11-29)

- **Links.** HRMS stores the payroll journals' reference on `Journal Entry Account` (`reference_type = Payroll
  Entry`), not on the slips, so both journals hang off the Payroll Entry: Standard payroll = Payroll Entry → Salary
  Slip (Header Link), → JE·Journal Entry (accrual), → JE·Bank Entry (Payment Reference). The Payment Reference spec
  gained a target DocType (`Journal Entry Account` → Journal Entry) and a per-child allow-list.
- **Employee Advance → Expense Claim** is a Header Link on the child `Expense Claim Advance.employee_advance` (the
  `Link Field` kind is not mined). It explains HRMS's hand-built `get_expense_claim` Code edge, which is dropped.
- **No setting gates** (ruling): no Payroll Settings / HR Settings field switches an edge on or off (they change
  accounting detail, notifications or approval rules, not which document follows which).
- **Approval** of Expense Claim is the `approval_status` field in HRMS; it is checked only through a Workflow rule frozen
  in the pack (demo Workflow "Intel Expense Approval", approver role Expense Approver). Without one the case carries a
  note, never an exception (`checks.FIELD_APPROVALS`).
- **One owner per Journal Entry** (review fix I1): JEs are claimed by their accounts-row references
  (`nodes.CHILD_FILTERS`; payroll wins when both are referenced; unreferenced journals are in no cycle). HTP
  "Manual bank payment" was retired (`seed.RETIRED_VARIANTS`): an unreferenced bank entry can never be measured. Trading's
  HTP design was re-signed as v1.1 without it (v1.0 superseded, still in force for earlier cases).
- **System-booked steps** (review fix I2): Intel Cycle Member `system_booked`; HTP JE·Journal Entry (accrual) is set. Role
  checks skip it and the case notes "role not checked …"; the demo records the accrual as Hema, as capture would.
- **Cash Entry** joins the bank node row in both cycles (HRMS books a Cash Entry for an advance return without a bank mode
  of payment, and for payroll paid from a cash account); "Advance return" names both.
- **Lanes:** a member hint naming a family that only creates the DocType wins over the submitters, so Expense Claim and
  Employee Advance sit in the Employee lane (no other cycle's lanes change).
- **Missing app.** `Intel Cycle.required_app`; `NodeIndex` drops member DocTypes the site lacks, so extraction, mining
  and cases run on a site without hrms (cases of a cycle whose app is missing are not built) and the explorer says "App not installed".
- **Demo** (`demo/chains_hrms.py`, `demo/generate_hrms.py`): 12 employees per company, structure assignments dated
  before the window (unmeasured orphan cases), 6 monthly payroll runs Jun–Nov 2026 through HRMS itself (inline, ≤ 30
  employees), ~60 claims per company (70 % claim → PE, 20 % advance → PE → claim, 10 % claim → bank journal). Planted:
  Trading 2 direct salary slips (Path), Retail 3 payroll bank entries by HR (Role), Trading 4 claims submitted without
  the Approved state (Approval), Retail claims paid by journal (Path; not designed there). New demo users Hema (HR),
  Kiran (Employee, claimant) and Asha (Expense Approver); the accrual journal's events are recorded under Hema, as
  capture would, and the accrual node is flagged `system_booked` so role checks skip it with a case note.
- **Backlog.** An Additional Salary reaches its Salary Slip but is upstream of a slip that is downstream of the anchor,
  so it falls in no case; an advance's own Payment Entry likewise falls in no case (the anchor is the claim). A case
  walk that also collects ancestors of descendants would cover both.
- **Backlog (Plan 8 re-review).** N1: Journal Entry membership loads every journal of the listed voucher types for each
  cycle's case build; start from referencing journals and cache per run. N2: `system_booked` skips all events on the
  node (also hand-posted payroll journals) and is read from the live catalogue, not the signed snapshot. N3: an employee
  Payment Entry with any Journal Entry reference row leaves EXP even if it also pays a claim. N4: HRMS demo reset does
  not clean Advance Payment Ledger Entry rows.

### 4.7 Step 3 — Frappe CRM: design (E3 status-based cycles, 2026-11-29)

Verified against `apps/crm` 16.3.0 on intel.localhost: CRM Lead / CRM Deal `status` is a Link to CRM Lead Status / CRM
Deal Status (records with `position` and `type` ∈ Open / Ongoing / On Hold / Won / Lost; seeded New, Contacted, Nurture,
Qualified, Converted, Unqualified, Junk and Qualification, Demo/Making, Proposal/Quotation, Negotiation, Ready to Close,
Won, Lost). Both keep a child table `status_change_log` (CRM Status Change Log: `from`, `to`, `from_date`, `to_date`,
`log_owner`, `from_type`, `to_type`, `duration`), appended by `add_status_change_log` in `validate` whenever `status`
changes: one row per stay, `from` = the status entered at `from_date`, `to` = the next status set at `to_date` by
`log_owner` (blank while the stay is open). `convert_to_deal` builds the Deal by hand (`CRM Deal.lead` = the lead) and then
`mark_converted` sets the lead to Qualified with `db_set` — **no log row**. Neither DocType is submittable or has a
`company` field. The ERPNext integration (ERPNext CRM Settings, same site) adds Data field `crm_deal` on Quotation and
Customer and `erpnext_customer` on CRM Deal; it is off on intel.localhost.

#### 4.7.1 Engine extension E3

- **Status nodes reuse E1 ids.** A member row flagged `status_flow` (new Check on Intel Cycle Member) is one node per
  status: `CRM Deal·Proposal/Quotation`, label "CRM Deal · Proposal/Quotation". The values are read from the site's status
  records, ordered by `position` (explicit `discriminator_values` still win). Node `is_start` = status type Open, `is_end` =
  type Won or Lost; the graph node carries `status: {position, type}` for the layout. `discriminator_field` = the status
  field. Status rows never feed `nodes.discriminator_fields()` (mining stores no sub-type for them: a status is a point in
  time, not a property of the document) (R39).
- **Status log spec** — a seeded JSON registry `catalog/seed/status_logs.json`, read by `flowlane/intel/status.py`:
  `{doctype, status_field, status_doctype, order_field, type_field, log_table, from_field, to_field, from_date_field,
  to_date_field, user_field}`. CRM Lead and CRM Deal ship; any status-logged DocType (a custom app's included) reuses it with
  one row and a member flag (R40).
- **Transition kind `Status Change`** (Intel Transition kind option). The extractor adds one transition per spec'd member
  DocType (`from = to = DocType`, method `statuslog:<log_table>`, `link_child_doctype` = the log table, `link_field` = the
  to-field). It is not a link kind: the miner never writes Doc Links for it.
- **Edge rule.** Status Change edges are the (from status, to status) pairs that variant steps name (E1 rule 3). With no
  variant naming them, the explorer shows the position ladder (each status to the next), `in_variant` False (R50).
- **Walks.** `status.walks(doctype, names)` reads the log once per run and returns each document's visits
  `(status, ts, user, logged)`: the first row's `from` at its `from_date` (else creation) by the document owner, then each
  row's `to` at its `to_date` by `log_owner`. A chain gap (row *n*.to ≠ row *n+1*.from) or a current status that differs
  from the last logged one adds an **unlogged** visit (ts = the next row's from_date, or `modified`; user unknown). That
  covers `convert_to_deal`'s silent Qualified (R42). Status moves are not stored as Doc Links or Intel Events (R41).

#### 4.7.2 Cases

- A case still is the document set reachable from the anchor over Doc Links; a status document contributes its walk:
  `used` gains one `(from status node, to status node, "Status Change", name, name)` per move, and the document's entry is
  `(__new__, <entry status node>, Manual)` when no link leads into it. `node_of` keeps the current status (panel display).
  The case span (`first_ts` / `last_ts`) includes the visits.
- **Cross-document links attach at a moment** (R43): a link a → b reads a's node as a's status in force when b was created
  and b's node as b's entry status. So a conversion is `CRM Lead·Qualified → CRM Deal·Qualification` (Header Link) and a
  hand-off `CRM Deal·Won → Quotation`. Plain documents are unchanged (P2P / O2C / MFG / INV / HTP / EXP byte-identical).
- **Cross-cycle members are plain nodes.** CRM Deal is a plain end node of LEAD and CRM Lead a plain start node of DEAL,
  so each document's status walk is measured once, in its home cycle.
- **Back-moves and re-opens** (Negotiation → Proposal/Quotation, Lost → Qualification) are ordinary Status Change edges drawn
  against the position order; designed by a variant or a Path exception. No loop semantics (R44).
- **Terminal statuses** (Won / Lost) end the walk only by convention: a later move is just another move (R45).

#### 4.7.3 Checks

- **Path:** an undesigned status move — a deal jumping Qualification → Won skips the designed stages, so the pair itself is
  undesigned (unlike backflush, R37) — or an undesigned entry status or hand-off.
- **Role:** each *logged* move is checked as action `Status Change` against the design's role rows (lanes with write
  permission on the DocType; the generator adds them only for status-flow DocTypes); the lane is `log_owner`'s Intel User
  Lane for the case company at the move time. Unlogged moves are not role-checked (the case notes it). Created as usual (R46).
- **Approval:** none. CRM documents are never submitted, so a Workflow on a status DocType has no cutoff to check against;
  backlog (R47).

#### 4.7.4 Company (R48)

CRM Lead / CRM Deal carry no company. A case of a document without a `company` field takes the company of the
document's owner field (`lead_owner` / `deal_owner`, else `owner`), from that user's company-scoped **Intel User Lanes**:
the row valid at the document's creation (the latest on or before that day), else the user's **earliest** row (lanes are
usually entered dated "today", after the history they describe), else the site default company (Global Defaults). Several
rows valid at once (a manager in two companies): the latest `valid_from` wins, then the company name alphabetically. Never
the user's session defaults, which the user changes at will. The company is re-resolved on every run until the case is
**governed by a pack**; from then on it is **frozen** on the case, so a later lane, owner or session change does not move a
measured case (review fixes I2, N1). Lanes entered after the first exploratory mining therefore still re-home the
unmeasured cases — but only on a **full** mining run (or when one of the case's documents changes): incremental runs
select cases by modification time, so run a full mining after entering or editing lanes. `nodes.COMPANY_OWNER_FIELDS` lists
the owner field per DocType; the rule is applied to the case anchor (orphans: the keying document), and the miner gives a
link into such a document its target owner's company.

A lead's LEAD case and its deal's DEAL case can therefore be in different companies (an SDR's lead converted into an AE's
deal, owners in different companies). LEAD/DEAL statistics and the governance drawer count a hand-off by case membership,
not by the link's company, so the hand-off is never dropped from either side. The Quotation's own company is not used.

#### 4.7.5 Cycles (R38)

Two cycles, not one L2Q cycle: lead qualification and the deal pipeline have different owners and are signed separately,
and most leads never convert (a Deal-anchored cycle would hold them as orphans).

- **LEAD — Lead management** (anchor CRM Lead, `required_app = crm`): CRM Lead (status flow, Sales, start), CRM Deal (plain,
  Sales, end, cross-cycle).
- **DEAL — Deal pipeline** (anchor CRM Deal, `required_app = crm`): CRM Lead (plain, Sales, start, cross-cycle), CRM Deal
  (status flow, Sales, start), Quotation (plain, Sales, end, cross-cycle into O2C).
- **Links:** Header Link `CRM Deal.lead` ← CRM Lead (explains CRM's hand-built `create_deal` Code edge, which is dropped);
  Header Link `Quotation.crm_deal` ← CRM Deal (the integration's Data field; not mined where the field is missing).
- **Quotation in DEAL** is claimed only when `crm_deal` is set (`MEMBER_FILTERS`; a filter on a field the site lacks
  claims nothing), so O2C quotations keep their orphan behaviour (R49).
- **Variants** name CRM's default statuses (a renamed status makes the step unavailable, R52).
  LEAD: Standard qualification (default: new → New, New → Contacted, Contacted → Qualified, Lead·Qualified → CRM Deal);
  Nurture (Contacted → Nurture → Qualified); Convert before qualifying (Lead·Contacted → CRM Deal + the silent Contacted →
  Qualified); Disqualify (New → Junk, Contacted / Nurture → Unqualified); Re-open (Unqualified → Contacted).
  DEAL: Standard pipeline (default: Lead → Qualification, Qualification → Demo/Making → Proposal/Quotation → Negotiation →
  Ready to Close → Won, Deal·Won → Quotation); Direct deal (new → Qualification); Deal fast-track (Qualification →
  Proposal/Quotation, Negotiation → Won); Lost with reason (every open stage → Lost); Re-open (Lost → Qualification,
  Negotiation → Proposal/Quotation); Quote at proposal (Deal·Proposal/Quotation → Quotation).
- **No setting gates** (no CRM setting switches a hand-off on or off; FCRM Settings only change UI and SLA).

#### 4.7.6 UI, stats, demo

- Explorer / designer / pack / governance reuse the swimlane with a **state-machine layout** for status nodes: one row in
  position order, Won and Lost stacked in the last column, back-moves routed below. Labels "CRM Deal · Proposal/Quotation".
- Stats: a move's edge stat is the time spent in the from-status; node stats count visits by entry month (R51). The
  governance drawer lists the documents behind a status edge from the walks.
- Demo (both companies, Jun–Nov 2026): ~80 leads and ~50 deals each with back-dated logs; Trading planted: deals jumping to
  Won from Qualification / Demo (Path), stage moves by Meena (Accounts lane, Role); Retail planted: leads converted before
  qualifying and re-opened deals (Path, not designed there). A subset of Won deals hands off a Quotation (stays a quotation:
  O2C numbers unchanged). New demo user Rhea (Sales lane, default company Demo Retail Co) owns Retail's CRM records.

#### 4.7.7 Rulings (E3)

R38 two cycles · R39 status nodes from status records · R40 JSON log spec · R41 moves read from the log, not stored ·
R42 unlogged moves path-checked only · R43 links attach at the target's creation · R44 back-moves are edges ·
R45 terminal by convention · R46 role per logged move, action Status Change · R47 no approval · R48 owner's company ·
R49 Quotation claimed by `crm_deal` · R50 ladder fallback · R51 time-in-status stats · R52 variants name default statuses ·
R53 each step judged by the pack in force when it happened · R54 untrusted history is noted, not checked.

#### 4.7.8 As built (2026-11-29)

- Built as designed: LEAD 5 variants, DEAL 6; Trading designs LEAD (Standard qualification, Nurture, Disqualify, Convert
  before qualifying) and DEAL (Standard pipeline, Direct deal, Lost with reason, Deal fast-track); Retail LEAD (Standard
  qualification, Nurture, Disqualify) and DEAL (Standard pipeline, Direct deal, Lost with reason). Demo mined: LEAD 160
  cases / 4 exceptions, DEAL 100 / 9; other cycles unchanged.
- **Link source status ignores unlogged visits** (refines R43): an unlogged visit's time is `modified`, which moves with
  any later edit, so a conversion from Contacted reads `CRM Lead·Contacted → CRM Deal` even though CRM marks the lead
  Qualified right after. The silent Contacted → Qualified that follows is designed by Standard qualification, so an early
  conversion raises one Path exception, on the deal (the link's target).
- **Mined link company** (R48 extended): a link into a document without a company field takes the target owner's
  company in the miner (`links._owner_column`); Frappe would otherwise fill the Link field from the session user's default.
- **Role demo:** Trading's planted stage moves are Mohan's (Manufacturing lane, mapped from the window start): Meena's lane
  row starts 2026-10-28, so her earlier moves would read as "unmapped user".
- **Integration field:** the demo creates `Quotation.crm_deal` with CRM's own `create_custom_fields_in_frappe_crm` (system
  generated: Quotation stays *Standard*), without enabling the integration (no form script, no Item permissions).
- **Backlog:** a Workflow on a status DocType is not checked (no submit cutoff); the Customer hand-off (`Customer.crm_deal`,
  `CRM Deal.erpnext_customer`) is not mapped; status walks are loaded for every claimed document per run (fine at demo size,
  page them for large CRMs) — fixed in §4.7.9 (I3, I4).

#### 4.7.9 Review fixes (Plan 9 re-review, 2026-11-30)

- **I1 / R53 — pack per step.** A plain case is still judged whole by the pack in force at its anchor's creation. A case
  with status moves (E3) is judged step by step: each move and each link by the pack in force when it happened (a link: its
  target's creation), creation and Created/Submitted events by the pack at the anchor's creation. A deal created before the
  first signature is Measured from its first step after it; earlier steps are noted ("steps before the first signed pack are
  not checked"). An exception records the pack that judged it, and a status move's Path exception carries the move's time.
- **I2 — frozen, lane-based company** (§4.7.4 rewritten).
- **I3 — deleted and re-used documents (all cycles).** Intel Doc Link stores `from_creation` / `to_creation`. A full mining
  run prunes links whose source or target is gone or now has another creation (one anti-join per DocType), and fills the
  creations of older links. `Graph._load` reads the creation of every link end (existence check for unfiltered members too)
  and skips a link to a missing or re-born document, also on incremental runs. P2P/O2C/MFG/INV/HTP/EXP numbers unchanged
  (no such links existed). The CRM demo reset's own link cleanup was removed (redundant).
- **I4 — scoped walks.** Status logs are read on demand for the documents being walked (incremental runs: the changed
  cases only; full runs: once). `run_mining` builds one Graph per cycle and shares it with cases, checks and stats. The
  governance drawer answers a status move with one query on the log table (joined to the company's cases, limited) and a
  status link from the link rows plus the logs of their ends only. Mining on the demo site: full 19.1 s → 20.7 s (first
  run also back-fills link creations; the existence check reads ~3k creations), incremental 10.5 s → 8.0 s, drawer
  50 ms → 10–30 ms.
- **I5 / R54 — history the log cannot vouch for.** A visit records its source: `log`, `creation` (no log at all),
  `synthetic` (CRM's one-minute catch-up first row written after creation) or `unlogged`, and whether its status is a
  current record. An entry that is not from the log, and a move into or out of a status that no longer exists (renamed or
  deleted after the log was written), become case notes instead of Path checks. Stats ignore untrusted times. The pack page
  shows "statuses changed since signing" when a signed status step is no longer a status record.
- **Minors:** m1 plain-cycle test covers HTP/EXP, a real MR → PO link and the rebuilt hash of every signed O2C / MFG / INV /
  HTP / EXP pack; m2 a signed test pack proves the pack in force follows the owner's company; m3 `_has_fields` accepts
  Frappe's default fields; m4 the owner company always falls back to Global Defaults; m5 stats skip unlogged times.
  Deferred to the backlog: m6, m7, m8, m9 (below).
- **Round 2 (N1, n3–n7):** N1 the company is frozen only once the case has a pack (unmeasured cases re-resolve each run),
  and an owner without a lane valid at the creation day falls back to their earliest lane before the site default (§4.7.4);
  n7 concurrent lanes resolve by latest `valid_from`, then company name (documented); n5 the pack page also lists statuses
  created after signing that the design lacks (older undesigned statuses such as Junk are a design choice, not drift); n6 the
  drawer lists each document once per status move. Documented, not changed: n2 an incremental run hides a link whose end's
  creation was back-dated after mining until the next full run (Frappe never changes `creation`; demo / tooling only); n3 a
  step judged under a later pack files its exception under that pack, while the case verdict and `Intel Case.pack` stay with
  the case's pack; n4 a deal imported after signing gets a logged entry (import runs `validate`) and so a `(new) -> <status>`
  Path exception — expected noise during migrations.
- **Backlog (re-review):** m6 a converted lead later moved in the UI closes the open log row (`Contacted → Converted`), so the
  silent Qualified disappears from the walk — infer it from `CRM Lead.converted`; m7 drawer and case lists use `get_all`,
  bypassing CRM's org-hierarchy permission query for CRM Lead / Deal names; m8 pack and design diagrams read live status
  records (order, Won / Lost colour) — freeze `status {position, type}` in new E3 snapshots; m9 long status names are cut
  at 22 characters in plain node labels and the state-machine layout assumes one status DocType per cycle; stats are still
  recomputed over every case document per run (incremental runs load all walks for stats); unlogged moves are not listed
  in the drawer.

### 4.8 Step cards (consultant view) — design (Plan 10, 2026-12-06)

Product direction (user, 2026-12-06): consultant view first — discovery X-ray, fit-gap with fix type, signed pack, build
completeness, UAT. Post-go-live customer governance is **on hold**: not extended, not broken (P2P … DEAL cases and
exceptions stay identical). A cycle map says *which documents follow which*; a consultant also needs what happens
**inside** each step: the fields a user fills, the rules that block, the buttons that lead on, who is told, what prints,
and which of it this client changed. That is the **step card**, one per DocType (sub-type and status nodes reuse their
DocType's card, §4.8.4).

#### 4.8.1 What a card holds

Every item is tagged **Standard / Configured / Custom** (R56) with its source: `app/path/file:line` for code and JSON,
`<DocType> <record name> · modified <date>` for a database record.

| Section | Items | Read from |
|---|---|---|
| Who | lane and roles (`site_config.lane_for`), permission rows per role (create / submit / cancel / amend, permlevel), Custom DocPerm flag, active Workflow (states, transitions, conditions — `site_config.workflows_for`) | DocPerm / Custom DocPerm, Workflow |
| Fields to fill | every data field of the site meta with `reqd`, `mandatory_depends_on`, `depends_on`, `default`, `fetch_from`, `read_only`, `hidden`, `permlevel`, `in_list_view`; child-table fields grouped under their table; naming (`autoname`, naming-series options, Document Naming Rules); link fields restricted by User Permissions; Accounting Dimensions on the DocType; dynamic rules from JS (`toggle_reqd`, `set_df_property`, `toggle_display`, `toggle_enable`, `set_query`) | DocType JSON on disk vs `frappe.get_meta`, Custom Field, Property Setter, User Permission, Accounting Dimension, Document Naming Rule, JS |
| Rules that block | `frappe.throw(...)`, `frappe.msgprint(..., raise_exception=…)`, `raise <X>Error(...)`: enclosing method, nearest `if` (negated in an `else`), message literal (`_("…")` unwrapped); Server Script throws (event); JS `frappe.throw` in form / client scripts | AST over controller + same-app bases, `override_doctype_class`, `doc_events` handlers, Server Script code; acorn over JS |
| Buttons to next step | `add_custom_button(label, handler, group)` with the method it reaches (`open_mapped_doc` / `map_current_doc` / `frappe.call` / `xcall` method literal, or `new_doc` / `set_route` DocType), linked to the Intel Transition whose `method` matches; documents a Server Script creates (Plan 7 hand-built scanner) | form JS, `doctype_js` hooks, Client Script |
| Notifications & assignments | Notification (event, condition, channel, recipients by role / document field / cc), Assignment Rule (rule, condition, users), Auto Repeat (allowed + active schedules), Webhook (event, condition, URL host only) | DB |
| Print | Print Formats (name, standard / custom, type, disabled), the default one (meta, Property Setter) | Print Format, Property Setter |
| Customisations | every non-Standard item above in one list, plus `doc_events` hooks and `override_doctype_class` of custom apps | all |

Field diff: the standard JSON is the owning app's `<module>/doctype/<x>/<x>.json`; each site field is Standard (in that
file, or added by a standard app — system-generated Custom Field), Configured (user-made Custom Field) or Custom (Custom
Field of a custom app's module). Each Property Setter is a change `property: <value on disk> → <value>` on its field (or
on the DocType), tagged the same way by `is_system_generated` / module.

#### 4.8.2 Engine

- **Package `flowlane/intel/stepcard/`**: `origin.py` (tags, sources), `fields.py` (disk JSON vs meta), `pyrules.py`
  (pure AST rules + class chain), `jsscan.py` + `js_scan.cjs` (JS bridge), `config.py` (DB readers), `card.py` (assembly,
  cache, frozen card). Code is parsed, never imported or run — Python with `ast`, JavaScript with acorn.
- **Storage (R55):** computed on demand per DocType and cached in Redis under a stamp (last Extractor Run + per config
  DocType `count` / `max(modified)` for this DocType + the DocType's own `modified`). Extraction does no card work.
- **Class chain (R57):** the controller class (or the `override_doctype_class` class) and its bases resolved through the
  module's own imports, while they stay in the same app (ERPNext's PO → BuyingController → SubcontractingController →
  StockController → AccountsController → TransactionBase → StatusUpdater; Frappe's `Document` is another app). A base
  method that the subclass redefines without calling `super().<name>()` is dropped.
- **JavaScript (R58):** `node` runs `stepcard/js_scan.cjs` with acorn (flowlane's `frontend/node_modules`, else Frappe's)
  once per card over every JS source (form JS, `doctype_js`, Client Scripts); the scanned code is only parsed. A source
  that does not parse is listed with its error; no node / no acorn → JS sections empty plus a card note.
- **Buttons → transitions:** a handler is followed into same-file functions it calls (`me.x()`, `this.x()`,
  `frm.trigger("x")`, `frm.events.x(frm)`, one level), then the first method literal wins.

#### 4.8.3 Signed pack (R59)

New snapshots carry `"schema": 2` and `step_cards: {step_id: frozen card}`. A frozen card keeps only the low-noise view —
non-Standard items, mandatory fields, Standard property changes excluded — and no timestamps, record dates or code line
numbers (files stay), so a re-save or a code move does not change the hash. Stored snapshots are never rebuilt:
existing packs keep their content_hash (checked over every pack on the site). Lane slices add `step_cards` of the
lane's steps only when the snapshot has them, so schema-1 slices hash as before; the first pack after this change
re-signs every lane once. `diff_snapshots` reports step-card items added / removed / changed per step.

#### 4.8.4 Sub-type and status nodes (R60)

A node `DocType·value` shows its DocType's card with `focus = {field, value}`. An item whose condition text (depends_on,
`if` condition, Notification condition, JS) names another sibling value of the same discriminator but not this one is
tagged `scope: other` and hidden by default.

#### 4.8.5 UI

The explorer node panel gets two tabs, *Overview* (as today) and *Step card*. The card shows the seven sections, each
item with a Standard / Configured / Custom chip and its source; the toggle **Show standard** is off by default: only
Configured / Custom items and mandatory fields (plus Who) show, with "N standard hidden" per section. The panel widens to
32 rem on the card tab and scrolls inside itself. The pack page lists the frozen cards of a schema-2 pack under the map.

#### 4.8.6 Rulings (step cards)

- R55 on-demand + cache, no Intel Step Card DocType — cards are needed per click and at pack freeze (≈10 steps), the
  extractor stays as fast as today — cost if wrong: a landscape-wide card query is slow; add a DocType filled by the
  extractor later.
- R56 Standard = shipped by a standard app (Intel Settings › Standard Apps: disk JSON / code, system-generated records
  without a custom module); Configured = records made on this site (user-made Custom Field / Property Setter, Client and
  Server Scripts, Notification, Workflow, Assignment Rule, Webhook, non-standard Print Format, Custom DocPerm, Naming Rule,
  User Permission, Accounting Dimension); Custom = code or fixtures of a non-standard app — this is the fix type
  (config vs code) the fit-gap needs — cost if wrong: a Server Script (stored Python) reads as configuration, not code.
- R57 class chain within the owning app; a redefined method without `super()` drops the base's rules — cost if wrong:
  rules reached only through mixins or other apps' bases are missed.
- R58 acorn via node, not a Python JS parser (none installed in the bench env; acorn already ships with the frontend) —
  cost if wrong: a production site without node_modules shows no JS items (card note says so).
- R59 schema-2 snapshot with frozen low-noise cards; stored snapshots untouched — cost if wrong: one forced full re-sign
  on the first pack after upgrade.
- R60 sub-type / status relevance by text match on sibling values — cost if wrong: a rule that applies by a value it
  does not spell (helper function) shows on every sibling.
- R61 plain English only for `not self.<field>` and `self.<field> <op> <literal>`; otherwise message + condition — cost if
  wrong: technical text where a phrase would help.
- R62 API Server Scripts attach to a step when their code names the DocType as a string literal — cost if wrong: a
  script reaching the DocType through a variable is not listed.
- R63 Webhook URL shown as host only (query strings carry secrets).
- R64 Frappe CRM `CRM Form Script` and its Vue UI are not read (CRM steps show Python, DB config and standard Desk JS
  only) — backlog.
- R65 Server Scripts are listed even when disabled (record or bench); the card flags them and notes they do not run.

#### 4.8.7 As built (2026-12-06)

- Built as designed (`stepcard/`: `origin`, `fields`, `config`, `pyrules`, `jsscan` + `js_scan.cjs`, `card`; API
  `api/stepcard.get_step_card`). Purchase Order card: 155 field items, 128 Python rules (PO → BuyingController →
  SubcontractingController → StockController → AccountsController → TransactionBase → StatusUpdater), 17 form-JS
  buttons (Create → Purchase Receipt / Invoice / Subcontracting Order linked to their Mapper transitions; Get Items From
  → incoming MR / SQ mappers). Cold build ≈ 1.1 s, cached ≈ 15 ms; JS scan of PO form JS ≈ 70 ms in one node call.
  Extraction unchanged (no card work): 6.8 s before, 5.7–7.9 s after.
- **Schema-1 rebuild (R66):** `build_snapshot(map, schema=1)` builds the pre-card shape. The regression guards that
  rebuild an unedited signed design (test_snapshot, test_status) now rebuild at the schema the pack was signed with;
  the submit dialog uses schema 1 (lanes only, no card work).
- **Dimension fields:** a system-generated Custom Field that an Accounting Dimension made reads Configured ("Accounting
  Dimension Branch"), not Standard.
- **Sub-type scope:** longest value first, so `Material Transfer for Manufacture` does not count as `Material Transfer`.
- **R67 — PDF unchanged:** frozen cards are shown on the pack page, not in the PDF (keeps the pack 4–8 pages) — cost if
  wrong: a signatory reading only the PDF does not see field / rule detail.
- **Demo:** `demo/stepcard_demo.py` on Purchase Order (two Custom Fields, a `schedule_date` setter, Client Script,
  Server Script saved *disabled* — an enabled DocType Event script raises `ServerScriptNotEnabled` on every PO save of a
  bench that disables scripts, which broke the governance tests on the first try —, Notification, Assignment Rule, Print Format); governance numbers and verify unchanged.
- **Backlog:** buttons whose handler lives in another JS file (ERPNext `transaction.js`: Payment, Payment Request) show
  no target; child-DocType Client Scripts and `CRM Form Script` are not read; rules in other apps' base classes are not
  followed; cards are not precomputed for the landscape.

#### 4.8.8 Fix wave after review (2026-12-06)

Amendments to R55–R67 (Plans 11–13 number new rulings from R68, so these are lettered):

- **R56a — Origin of Custom Fields and Property Setters by declaration.** Frappe saves app-installed fields and setters
  as system generated with no module, so `is_system_generated` alone does not say who made them. Each installed app's
  code is parsed (`stepcard/declared.py`, `ast` only) for install declarations — literal DocType + fieldname (+
  property, + value) in `create_custom_field(s)` calls, `{DocType: [field dicts]}` dicts (named lists and `+` followed),
  `{"dt", "fieldname"}` / `{"doc_type", "property"}` dicts, `make_property_setter` calls (loops over literal tuples and
  f-strings followed) — and its `fixtures/*.json`. Order: a custom app's module or declaration → **Custom**
  (`via <app>`); user-made → **Configured**; a standard app's declaration (setter value matching) → **Standard**
  (`via <app>`); a setter that changes nothing → Standard and not listed; a system-generated setter that a DocType
  controller makes (settings screens, Print Format "Set as default", List View Settings, Company …) or a standard
  app's run-time code naming the field → **Configured** `via <Settings>`; anything else → **Configured
  (unattributed)**. Calls inside a DocType controller are settings sites, never install declarations; the scanner's own
  package (`flowlane/intel`, demo and tests) and test files are skipped. Index cached in Redis under the installed apps
  and each app's `.git`/`hooks.py`/`patches.txt` times; cold build ≈ 3 s. On intel.localhost: HRMS's Company fields →
  Standard via hrms, ERPNext's UAE regional fields → Standard via erpnext, PO `in_words.print_hide` → Configured via
  Global Defaults, PO default print format "Purchase Order Classic" → Standard via erpnext (install), 10 system fields
  remain unattributed site-wide (CRM's, `impersonate`). — why: "every site customisation must be listable" and a
  client app's `after_install` fields must read Custom — cost if wrong: a declaration built from run-time values
  (not literals) reads unattributed (shown, flagged), never silently Standard.
- **R59a — Frozen cards are design only, complete and fresh.** No user counts (User Permission items say which link
  fields are restricted, not by how many users), no assignment users, no Auto Repeat counts; the Client and Server Script
  lists (name, event, disabled, origin — no code), non-Standard form handlers and the notes are frozen; a card that
  cannot be built, or whose JavaScript could not be read, stops `submit_for_review` with the reason instead of
  freezing an error. Cards are built fresh at freeze time (never from the cache, ≈ 1 s per step); the cache stamp now
  also covers installed apps, Installed Application, Intel Settings, standard apps, the bench Server Script switch and
  the declaration index, and every file a build read (base controllers, hook and override modules, `doctype_js`) is
  re-checked by mtime on read. — why: a new employee's user permission must not force a re-sign — cost if wrong: a
  pack freezes slightly less than the live card shows (who holds permissions), by design.
- **R59b — First schema-2 pack.** `change_summary.schema_upgrade = true` and a banner on the pack page explain why every
  lane re-signs; the version follows the lanes without cards (minor bump when the design did not change).
- **R62a — Every kind of customisation.** Hooks are read per declaring app: `doc_events` (also `"*"`, flagged
  `all_doctypes`), `override_doctype_class`, `extend_doctype_class` (rules read like the override class),
  `has_permission`, `permission_query_conditions`, `doctype_list_js`, `doctype_tree_js`, and
  `override_whitelisted_methods` of the DocType's module or of a method its buttons call — the button and its
  transitions say "overridden by <app>" (Custom when the app is). Server Scripts of type Permission Query (by reference
  DocType) and Scheduler Event (when the code names the DocType) are listed. Disabled Notifications, Assignment Rules,
  Webhooks and Client Scripts are listed and flagged, as Server Scripts (R65). Rules in `doc_events["*"]` handlers are
  not read into the card (they run for every DocType; the hook is listed).
- **R63a — Who sees what.** `get_step_card` requires the node's DocType to be a member of the cycle and read permission
  on it. Intel Consultant / System Manager get the full card; everyone else a redacted one: string literals masked in
  conditions of site records (Server / Client Script, Notification, Assignment Rule, Webhook, Workflow), assignment
  users replaced by a count, webhook hosts hidden. Frozen cards are always redacted and carry no condition of a Server
  or Client Script item at all (the plain-English line stays). App code on disk is not masked.
- **Demo (M8):** the `schedule_date` setter is now `mandatory_depends_on = eval:doc.custom_capex` (the earlier
  `reqd 0 → 1` is removed by `setup()`), the Client Script's project filter applies to capex orders only, and `setup()`
  re-disables the demo Server Script when an earlier run left it enabled.
- **Not done:** a "changed" bucket in the step-card diff (items still read as removed + added; keys no longer collide);
  shadowing across the override and ERPNext chains (an override method without `super()` still shows the ERPNext
  method's rules).

#### 4.8.9 Second review round (2026-12-06)

- **R59c — Frozen cards keep the design that redaction hides, and signing never depends on node.** Every item whose
  text is masked or dropped (site-record conditions, custom-app code conditions, webhook hosts, workflow transitions)
  keeps `condition_digest` = digest of the whitespace-normalised text before masking (keyed, R59d); workflows add
  `workflow_digest`.
  A threshold change in a Server Script, a Notification condition or a Client Script button therefore changes the lane
  hash and re-signs the lane, without putting the literal in the pack. node is found from site config
  `flowlane_node_path`, PATH, /usr/bin and /usr/local/bin, nvm (`$NVM_DIR`, `~/.nvm`, newest version), then
  the bench's `node_modules/.bin`; acorn from Flowlane's frontend, Frappe's or the bench's `node_modules`, then the
  global modules beside node. When JavaScript still cannot be read, `submit_for_review` is refused with the reason
  unless the consultant gives `js_unread_reason`; the step's frozen card then carries the "JavaScript not read: …" note
  and `js_unread_ack` (both hashed) and the pack page shows a banner. — why: a production worker under supervisor or
  systemd often lacks the nvm PATH, and a hidden threshold must still force a re-sign — cost if wrong: a pack signed
  with an acknowledgement lacks that step's buttons and script rules, in plain view.
- **N3:** a `{dt, fieldname}` dict is a declaration only when it is a Custom Field record (`"doctype": "Custom Field"`)
  or a field definition (`fieldtype` / `insert_after` / `label`); a `{doc_type, property}` dict only with a value — lookup
  filters (`frappe.db.exists("Custom Field", {...})`) no longer turn a field Custom.
- **N4:** a redacted card rebuilds its customisations list from the masked items. **N5:** acorn's `(line:column)` is
  stripped from frozen notes. **N6:** a button keeps its own origin when a custom app overrides its method; it says
  "overridden by <app>" and the override is the Custom hook. **N7:** conditions from custom-app Python are masked for
  non-consultants and in frozen cards (with their digest).
- **Not done:** N8 (the declaration index ignores uncommitted edits for up to 24 h; a consultant "rebuild" action is
  backlog — committed or deployed code always refreshes it).

#### 4.8.10 Final round (2026-12-07)

- **R59d — node, digests and the acknowledgement are hardened.** The Intel Settings Node Path field is removed: a
  configured node comes only from site config `flowlane_node_path`, set by whoever runs the bench. Every configured or
  discovered binary is used only if its real path is named `node…` and `--version` answers `v<digits>` (checked once per
  path and mtime); node runs by its real path. `condition_digest` and `workflow_digest` are HMAC-SHA256 under a key
  derived from the site's encryption key, so hashes stay deterministic on the site while a short literal cannot be
  recovered by hashing guesses; stored packs had no digests and are untouched. The consultant's reason is whitespace
  normalised and capped at 500 characters (server and dialog). `snapshot.rebuild_args(stored)` gives the schema and the
  stored acknowledgement, so the "unedited design rebuilds to its signed hash" guards reproduce reason-signed packs. —
  why: an Intel Consultant must not be able to point the server at an arbitrary binary — cost if wrong: a bench without
  node on any known path needs one line of site config.

### 4.9 Requirement register and two-step sign-off (Plan 11, 2026-12-07)

#### 4.9.1 Design

The OneBook Requirement & Solution Standard (`2026-12-06-onebook-requirement-standard.md`) makes one requirement model
per client and cycle the source of every document. Plan 11 builds its core: §5 IDs (client codes, catalog step codes,
R / G IDs), §7 the register (requirements with gap elements, fix type, tier, size, proposal, senior approval), §2.4 the
two-step sign-off (stage A before the conference-room pilot, stage B after it), and §3 the client and builder views with
placeholders for the sections later plans build (9–13 inventories and tests, 15 traceability). The plan is
`docs/superpowers/plans/2026-12-06-process-intel-p11-requirement-register.md`.

#### 4.9.2 As built

- Task 1 — `Intel Client Code` (Intel Settings), `Intel Catalog Step` seeded from `catalog/seed/step_codes.json` (66
  codes), `Flowlane Map Step.intel_step_code`, assigned on generate / regenerate / manual step / clone; backfill patch.
- Task 2 — `Intel Requirement`; `Intel Gap` reused as the gap element (new fields; `acceptance_test` required only on
  legacy rows; status Withdrawn); `register/fixtypes.py` (18 fix types, 22 needs), `register/requirement.py`,
  `api/register.py`; role *Intel Senior Consultant*.
- Task 3 — `register/migrate.py` + patch: the 2 demo gaps became DTC-P2P-R001/R002 (legacy, Proposed); client code DTC
  created from the company abbreviation. Only new fields are written, so every pack and unedited design keeps its hash.
- Task 4 — snapshot schema 3 with stages, `signoff/stages.py` (blockers), `Intel Context Item`, pack fields `stage`
  (Full / A / B), `base_pack`, `app_versions`; patch `intel_pack_stage_full`; governance filtered to Full + A.
- Task 5 — `register/sections.py`, `register/document.py`, `Intel Decision`, `templates/intel_document.html`, client
  PDF; designer API returns register summary, context, decisions and node step codes.
- Task 6 — pages `RequirementRegister.vue`, `CycleDocument.vue` (own-root scroll), register / context / decision
  components, stage choice and blockers in the submit dialog, stage badge and B register table on the pack page.
- Task 7 — `demo/register_demo.py`: Trading P2P A v2.1 + B v1.0, Trading O2C A v1.1 + B v1.0, all effective now.

#### 4.9.3 Rulings

- R68 step code = document subprocess + node order (plain node `.01`, then sub-types, then statuses); seed committed and
  append-only — why: codes must be the same across clients and survive catalogue growth — cost if wrong: renumbering a
  cycle needs a mapping table.
- R69 `Intel Gap` is reused as the gap element (not a new DocType) — why: legacy rows, the designer's gap badges and the
  write guard keep working, and old snapshots keep reading the same four fields — cost if wrong: one DocType carries both
  legacy and register columns.
- R70 schema ≤ 2 snapshots read only legacy gaps (`legacy = 1` or no requirement) through their four frozen fields — why:
  a register element added later must never change an old rebuild — cost if wrong: none found; all 19 stored packs
  recompute after migration.
- R71 `SINCE_SCHEMA` / `UNTIL_SCHEMA` per key; schema 3 stage A drops `gaps`, adds `stage`, `context` and step codes —
  why: Plans 12 and 13 add keys the same way — cost if wrong: the first A pack re-signs every lane once (said on the
  pack page).
- R72 B packs are never governed; Full and A version and supersede together, B in its own group — why: governance
  measures the flow, not the register — cost if wrong: a B-only change is invisible to governance (intended).
- R73 B requires the current signed A (the design still rebuilds to it); B stores its `base_hash`, `rebuild_args`
  passes it back — why: the client signs requirements against a known flow — cost if wrong: any §0–6 edit forces A to
  re-sign before B.
- R74 the proposal is the highest-risk code the ticked needs and evidence require, with a split hint when they map to
  several codes — why: the cost of customisation is visible up front — cost if wrong: the consultant overrides.
- R75 every element needs senior approval; the T3 rule (Must + named reason) is enforced at approval and at B submit;
  changing fix type, tier, size or reason resets approval — cost if wrong: a reworded reason needs re-approval.
- R76 client codes are per company and locked once a requirement uses them — why: IDs are never reused — cost if wrong:
  a rename needs a migration.
- R77 app versions are frozen on the pack, never hashed — why: a bench upgrade must not invalidate a signed pack —
  cost if wrong: the version list can differ from what a rebuild sees.
- R78 the demo re-signs Trading P2P and O2C effective now — the home cards show the new A (no cases yet), the superseded
  pack keeps its cases; verify unchanged — cost if wrong: none for verify.
- R79 proposal order: highest tier first, then fix-type table order (I1 sits after X3 in the table, so tier decides) —
  why: tier is the upgrade risk the standard ranks by — cost if wrong: an I1-vs-C7 tie picks I1.
- R80 the start node is `<CYCLE>.00.00`, manual steps `<CYCLE>.99.<nn>` (per design) — why: they are not catalogue
  DocTypes — cost if wrong: manual codes differ between clients (they are client-specific anyway).
- R81 client-specific codes: an extra status / sub-type gets `.91+` in its DocType's subprocess, an unknown DocType
  subprocess `91+` — why: catalogue codes stay identical across clients — cost if wrong: two clients' `.91` mean
  different things (they are marked client_specific).
- R82 22 business needs, not 21: the plan's count disagreed with its own table; the table wins — cost if wrong: none.
- R83 a gap row saved without a requirement is legacy (validate sets it) — why: the classic gap API keeps working and
  its rows stay in schema ≤ 2 — cost if wrong: such rows never reach a B pack until filed under a requirement.
- R84 B lane slices = the lanes of its requirements + Overall (step-less requirements and `base_hash`) — why: the same
  lane owners sign the rows on their steps — cost if wrong: a requirement moved between steps re-signs both lanes.
- R85 a clone re-IDs requirements and elements under the target company's code, resets approval, skips withdrawn
  elements — why: IDs are per client — cost if wrong: cross-client traceability is by story, not ID.
- R86 migrated requirements are Must / Gap with elements Proposed; archived maps migrate too (guard allows it under the
  migration flag) — why: legacy gaps were signed scope, and history must be complete — cost if wrong: the consultant
  curates them (the demo does for R001/R002).
- R87 existing lane tests touch a lane with an Intel Rule instead of an Intel Gap — why: gaps left the A snapshot —
  cost if wrong: none.
- R88 a stage-B pack's PDF and page draw the flow of its base A; the live client view shows the latest signed A and B
  in §0 while its content is the live draft — cost if wrong: none.
- R89 the demo keeps the two migrated requirements and curates them (Config, Should / Could): Trading P2P has 14
  requirements, not 12 — why: IDs are never reused, so they cannot be dropped — cost if wrong: none.
- R90 B submit and the B prepare call build B with an explicit base (`base_hash=None` for scopes only), and `get_pack`
  for B returns the base's graph and step names — cost if wrong: none.

#### 4.9.4 Open points

- Sections 9–13 and 15 are placeholders; Plan 12 adds acceptance tests (its checks append to `stages.BLOCKER_CHECKS`).
- The demo register's Must share is about 76 % of effort for Trading P2P (above the 60 % warning): left visible on
  purpose as a demo of the warning.

#### 4.9.5 Fix wave after review (2026-12-07)

Review: one Critical (a consultant could approve an element through the classic gap API, Desk or REST), eight
Important, fourteen Minor. Fixed as below; rulings continue the §4.9.3 list.

- R91 approval fields (`approval_status`, `approved_by`, `approved_on`, `approval_comment`) are server-set: only
  `approve_gap` (it marks the document `via_approval`) may change them; an insert already approved and any other change
  are refused (PermissionError), the classic gap API and the register API strip them, `approval_status` is read-only;
  Intel Senior Consultant or System Manager approve — why: R75 and an unforgeable `approved_by` — cost if wrong: a
  System Manager can approve (they could edit the DB anyway).
- R92 `gap_id`, `requirement` (Intel Gap) and `company`, `cycle`, `client_code`, `seq` (Intel Requirement) are
  `set_only_once` and checked in validate; `legacy` changes only when a pre-register row is first saved; a withdrawn
  element stays withdrawn — purge and migration flags bypass — cost if wrong: a mistaken requirement link needs a new
  element (the old one is withdrawn).
- R93 a stage-B pack follows its A: approving a B whose `base_pack` is not the current A is refused; signing a new A
  (or Full) withdraws B packs in review and supersedes signed B packs on an older A; B versions continue from the
  superseded B; the pack page flags a B whose A is no longer Signed — cost if wrong: every A re-sign needs a B re-sign
  (lanes with unchanged requirements carry their approval).
- R94 the register endpoints scope by company like packs (`api/register._intel_map` checks Company User Permissions;
  pinned views and the client PDF read the pack through `_readable_pack`; `approve_gap` checks the element's design).
- R95 the client view's step cards (§4, screen and PDF) are business lines grouped as fields to fill (label, required
  / required in some cases), rules that block (message, event, not active), buttons, approval workflow, notifications
  and assignment rules, prints, access (dimensions, user permissions), each tagged Standard / Configured / Custom, plus
  a count of other customisations; hooks, handlers, field names, naming JSON and code paths stay in the builder view;
  format placeholders in messages read "…".
- R96 a pinned client view presents only Signed or Superseded packs as signed (Superseded is noted); any other status
  reads as a draft with a banner and a PDF watermark and footer; a Full pack shows the gaps it signed in §7.
- R97 row shapes are versioned (`snapshot.ROW_SINCE`, `row_keys`, `shape_row`) for steps, requirements, gap elements
  and context; `_project` uses them; `test_row_shapes` pins the schema-3 shapes — why: a later plan adding a row key
  must not change a stored pack's rebuild.
- R98 a B snapshot reads each requirement's lane and step code from its step at build time (not the value cached on the
  requirement) — the same values for every stored pack today.
- R99 rejecting a requirement withdraws its live elements; the register API refuses `source = Migrated`; an edit that
  does not change the needs or evidence keeps the stored proposal and basis.
- R100 classic gaps not filed under a requirement block stage B (they are in no schema-3 pack).
- R101 `get_governance` refuses a stage-B pack.
- R102 a clone copies business context and decisions and checks the target's client code before copying anything.

Minors fixed: 1 (R98), 2 (R100), 3 / 4 / 6 (R99), 5 (R92), 7 (R101), 8 (submit dialog ignores a stale answer), 9
(document page reloads on a new design), 10 (demo back-dating limited to Full / A), 11 (demo teardown keeps context
while an A is signed), 12 (R102), 13 (`test_ids` rollbacks in cleanup). Skipped: 14 (NULL stage) — the column is
added with default Full and the patch fills every row; accepting NULL in every governance filter would hide a real
data error.

### 4.10 Acceptance tests, UAT and traceability (Plan 12, 2026-12-07)

#### 4.10.1 Design

Standard §6 (acceptance tests and UAT), §5 (traceability and build completeness) and document sections 12, 13 and 15.
Every Must requirement and every live gap element gets a Gherkin test; the library of standard tests per cycle and path
is adopted into a design; build artefacts are tagged with the element's G-ID (or linked by hand); UAT runs record a
result per test and the business owner signs the run; the audit view traces step → requirement → element → artefact →
test → result → sign-off and reports customisations nothing documents as *Undocumented*. The plan is
`docs/superpowers/plans/2026-12-06-process-intel-p12-acceptance-uat-traceability.md`.

#### 4.10.2 As built

- Task 0 — Plan 11 re-review Minors 1, 2 and 7: an insert never brings its own `gap_id` / `legacy`; `last_gap_no` is
  server-only; `approve_gap` resolves the element and checks its design; step-card events read as business words.
- Task 1 — `acceptance/gherkin.py` (parse, canonical render, negative detection), `Intel Acceptance Test` (kinds
  Standard / Requirement / Gap / Negative; Draft / Ready / Retired; test data; expected chain), test IDs, legacy
  acceptance text migrated to Draft gap tests (patch `intel_legacy_acceptance_tests`).
- Task 2 — `Intel Standard Test` library (`STD-<CYCLE>-T-nn`), drafted from the cycle's variants and blocking rules
  (`acceptance/library.py`), adopted per design with its values; P2P 21, O2C 18 library tests seeded.
- Task 3 — `Intel Build Artefact`, tag scan over record text and custom-app code (`acceptance/artefacts.py`), manual
  links, "Undocumented" customisations with link suggestions.
- Task 4 — `Intel UAT Run` with criteria and results (`acceptance/uat.py`): entry / exit criteria, testers, results with
  defects, mined evidence, business-owner signature with a results hash.
- Task 5 — snapshot schema 4 (stage B `tests`), stage-B test blockers, `acceptance/completeness.py`,
  `acceptance/trace.py` (+ CSV), document sections 12, 13 and 15 (`acceptance/doc_sections.py`), views `uat` / `audit`.
- Task 6 — pages `AcceptanceTests.vue`, `UatRuns.vue`, `AuditView.vue` (own-root scroll), Gherkin editor, result grid,
  criteria, trace table, completeness tiles; test counts and *Add test* on the register; §12 / §13 / §15 in the
  document view.
- Task 7 — `demo/acceptance_demo.py`: Trading P2P (27 tests, 12 standard) and O2C (16, 10 standard); tags and links;
  Trading P2P and O2C B re-signed at schema 4 (v1.1); DTC-P2P-UAT1 signed, DTC-O2C-UAT1 in progress.

#### 4.10.3 Rulings

(Plan 12's own numbering R79–R87 collided with Plan 11; renumbered from R103.)

- R103 test ID = the requirement's sequence + a letter (`DTC-P2P-T011a`, `…b`; `last_test_letter` row-locked on the
  requirement, never reused); a standard instance keeps its library ID (`STD-P2P-T-03`); an insert never supplies an ID
  — why: a test reads back to its requirement at a glance, and IDs are stable across retire — cost if wrong: a test
  moved to another requirement needs a new test (requirement / gap are immutable).
- R104 library drafting: a happy path per variant, negatives once per DocType on the first variant that uses it,
  only blocking rules whose message reads as business text; placeholders not found render as `[ref]` and are listed;
  library rows are matched by `draft_key`, curated rows are kept, vanished drafted rows retire — cost if wrong: a
  consultant curates a few extra drafts.
- R105 artefact tag convention: the G-ID in the record's free text (`TAG_FIELDS`) or in a comment inside / above the
  custom-app function; the scan re-derives Tag rows each time, Manual rows are kept — why: no new field on the client's
  customisations — cost if wrong: records without free text (Property Setter, Custom DocPerm) are linked by hand.
- R106 default criteria (entry: A current, B on it, every element built with an artefact, tests in scope Ready, testers,
  test data; exit: every test has a result, no open P1 / P2, open P3 has an exception note, owner accepts); Fail /
  Blocked need a defect reference and severity and leave the defect open; a later Pass closes it; signing ticks the
  owner's acceptance — cost if wrong: a stricter client adds manual criteria.
- R107 a schema-3 B (signed before tests were in packs) scopes UAT to all live (non-retired) tests of the design.
- R108 UAT sign-off is a results hash on the run (not a new pack stage) — why: UAT signs results, not design — cost if
  wrong: a "C" stage later can embed the hash.
- R109 mined evidence is advisory and read-only: cases whose path shows the test's expected chain, started in the
  run window, whose anchor document was created by the row's tester; it never sets a result.
- R110 stage B is blocked only by a Must requirement or a live gap element without a Ready test; artefacts and UAT
  results come after B and never block it — cost if wrong: none (they block UAT entry / exit instead).
- R111 coverage is per record (a Custom Field, a script, a code file), not per card item; set-up (User Permission,
  Accounting Dimension and its child fields, Naming Rule, setters made through a settings screen) is out of scope;
  an uncovered record is *Undocumented*, severity info, shown grey — why: on a takeover it is earlier work or scope
  creep, not a fault — cost if wrong: a reviewer links or ignores a few extra rows.
- R112 schema 4 adds stage-B `tests` rows (test_id, kind, req_id, gap_id, std_id, step_code, title, scenario,
  test_data, negative) for Ready tests only; `expected_chain` is builder-only and never hashed; a test sits on its
  requirement's lane, standard tests on Overall; stage A at schema 4 equals schema 3 apart from `schema` — stored packs
  rebuild at their own schema, so a schema-3 B stays current (the demo re-signs it once).
- R113 completeness: `GAP_WITHOUT_ARTEFACT` skips fix types with nothing to build (S0, S1, P1);
  `TEST_WITHOUT_RESULT` reads the latest non-abandoned run only; T3 without approval is reported too.
- R114 (Task 0) `gap_id` / `legacy` are forced on insert, `last_gap_no` / `last_test_letter` are server-only, `approve_gap`
  accepts a G-ID or name and checks the element's design; step-card events read "when saving", "when submitting", ….
- R115 §12 in a live client view lists the Ready tests a B would sign, pinned it reads the B snapshot; §13 shows the
  latest run (pinned: the run on that B); §15, the builder and audit views are always live and builder-only.
- R116 demo: UAT window 2026-11-02..30 (the demo event log ends 10 Nov, so 17 Nov would find no evidence); the demo
  teardown resets the run series and test letters of the demo designs after purging (demo only — IDs are never reused
  otherwise).

#### 4.10.4 Open points

- The library is drafted for P2P and O2C; other cycles draft on first adopt.
- `Intel UAT Result.attachment` is stored but has no upload control in the grid yet.
- The business owner and testers are typed as user IDs on the UAT page (no picker).

#### 4.10.5 Fix wave after review (2026-12-07)

Review: no Critical, six Important (I1–I6), eighteen Minor. Fixed as below; rulings continue the §4.10.3 list. R106 is
refined by R117; R116 by R122.

- R117 exit rule (decides R106): an open **Fail P1 / P2** always blocks sign-off; an open **Fail P3 / P4** and a
  **Blocked** test of any severity (not executed) block unless the business owner accepts an exception with a reason
  (`accept_exception`, owner only; `exception_by` server-set; the tester cannot write it); P4 counts; a new result or
  severity drops the accepted exception — why: the client, not the team or the tester, accepts residual risk — cost if
  wrong: an owner accepts more than a consultant would (it is their call and it is recorded).
- R118 UAT tests the current B: start needs the latest Signed B on the current A **and** the design must still rebuild
  to it ("Stage B changed since it was signed: re-sign B first"); sign re-checks that the run's A and B are still
  current and that every Ready test in scope has a row; completeness reports a Ready test missing from the latest run as
  TEST_WITHOUT_RESULT — cost if wrong: any test edit after B forces a B re-sign before UAT (intended).
- R119 separation of duties: the business owner is an Intel Approver without Intel Consultant / Senior Consultant roles
  (Administrator exempt for set-up); a tester is named explicitly (no default), is an enabled system user and is never
  the business owner; `process_map` never changes; `business_owner` and the window are frozen once the run starts.
- R120 the results hash binds the run ID, the A and B pack hashes and per row the tester, test date, result, defect
  reference, severity, open flag and the accepted exception (note and by whom); every read recomputes it (`get_run`
  `intact`, §13 "verified" / "results changed after sign-off", `uat.verify_signed_runs`); a signed run is frozen even
  for server saves; `reopen_run` (owner or consultant, reason kept as a comment) clears the signature.
- R121 builder roles only for the audit inputs: `untagged_customisations`, `list_artefacts`, `find_evidence` (it also
  writes only on an open run and returns its note), completeness, trace and CSV; `list_tests` hides drafts and the
  expected chain from read roles; an artefact's `ref_doctype` must be a customisation type (no record probing).
- R122 the acceptance demo keeps a manifest of what setup created (`intel_acceptance_demo` default) and teardown deletes
  exactly that — never by title, never a legacy (migrated) test, never a test held by any B pack (any status), never a
  record someone else made; test letters are no longer reset (IDs stay unique); only the run series is reset.
- R123 schema-4 `tests` rows are ordered by `test_id` (stable hash whatever the insert order); the two demo schema-4 B
  packs were re-signed once (v1.1 superseded).
- R124 small rules: `checked_by` of a manual criterion is server-set (a forged value is dropped), automatic criteria
  come only from the default keys; `record_result` clears a field sent empty and keeps one not sent; CSV cells that
  start with = + - @ are quoted; a standard test must come from the design's cycle; the client view's §13 shows whether
  an entry criterion held, not the builder's evidence; trace rows ignore steps without a code and take the B version
  from the test where the B carries tests.

Minors fixed: 1 (R123), 2 (R124), 3 (R117, R124), 4 (R121), 7 (R124), 8 (R121), 9 (R124), 12 (R124), 13 (request
guard `latestOnly`, form reset on run switch), 14 (R121), 18 (R124). Documented, not changed: 5 (a test retired mid-run
can only end as Fail / Blocked with an owner exception), 17 (Priya's role and the tags stay after teardown).
Skipped: 6 (counter race: uniqueness already refuses the duplicate), 10 (re-adopt refreshes Drafts by design), 11
(cross-design coverage: a later plan), 15 (performance; no user impact on demo sizes), 16 (`But` → `And` kept: the
canonical form is what is hashed).

#### 4.10.6 Second review (2026-12-07)

Re-review: the six Important findings fixed; two new Important (N1, N2) and eight Minor (R1–R8). Rulings continue
from R125.

- R125 tightening of R117–R122:
  - (N1) Administrator is never the business owner of a UAT run (no exemption, also not for set-up or tests): it holds
    every role, so a signature by Administrator is never a client approver's.
  - (R1) a new defect reference drops the owner's accepted exception, like a new result or severity.
  - (R2) the results hash is versioned in `hash_version`: v1 (empty; the R120 formula) and v2, which adds each row's
    evidence text and the manual criteria (kind, text, met, checked_by). New signatures are v2; a v1 signature keeps
    verifying under v1 (DTC-P2P-UAT1). The attachment and the mined evidence stay outside the hash (advisory).
  - (R3) reopen appends when, who, why and the full cleared hash (with its version and signing time) to `reopen_log`,
    a server-only field; the run tracks changes. The owner is not notified (the log and the comment show it).
  - (R5) `demo.verify.verify()` includes `signed_uat_runs` (`verify_signed_runs`); its `ok` needs it.
  - (R8) *Evidence* shows only to builder roles, matching `find_evidence`.
- R126 the acceptance demo never signs someone else's edits (N2). Before setup changes anything it checks each demo
  design's latest Signed A and B: the pack must be the demo's (named in the manifest's `packs`, or, signed before the
  manifest kept packs, signed by Administrator as "Demo approver" only) and the design must still rebuild to it. If
  not, it stops with "design changed since demo signed it: <design, stage, version, pack>: <changed sections>
  (design last saved by <user> at <time>); re-run with force_resign=True". `force_resign=True` signs as before. Packs
  are never deleted or re-signed by a fix: A v3.0 and B v1.2 of Trading P2P (signed by the demo on the 17:01 UI edits)
  stay, and whoever made those edits should review them.
- R127 (R4) teardown deletes a manifest name only while the record is still the demo's: on a demo design, made by
  Administrator, and for runs and tests a demo title (standard tests by kind). Anything else is kept and dropped from
  the manifest. A deleted demo run frees its ID (R116, R122): the next setup signs a new run under it.
- Documented, not changed: (R6) the `tests` rows were ordered by `test_id` inside schema 4 without raising the
  schema, so the superseded schema-4 B packs from before R123 (Trading P2P 5bbsh14b0k, the O2C v1.1) still re-hash but
  no longer rebuild; only Signed packs must rebuild. (R7) testers may hold consultant roles (R119 names them
  explicitly); a UI warning is a later improvement.

### 4.11 OneBook standard catalog and inventories (Plan 13, 2026-12-07)

#### 4.11.1 Design

The OneBook Standard Catalog for P2P and O2C, versioned per ERPNext major: curated variants (Recommended / Supported /
Discouraged), the settings inventory with the client's choices (§5), the curated standard tests, and the inventories of
document sections 9 (reports, prints, notifications), 10 (integrations) and 11 (data migration). Snapshot schema 5 signs
the choices and inventories. The plan is `docs/superpowers/plans/2026-12-06-process-intel-p13-standard-catalog.md`; it
predates Plans 10–12, so it was adapted to the code as built (rulings below).

#### 4.11.2 As built

- Task 1 — `Intel Catalog Version`, curated columns on `Intel Variant`, seed `catalog/seed/onebook/` (16.1, ERPNext 16;
  P2P 13 variants, O2C 10), `catalog/onebook.py` (`ensure_onebook_catalog` on migrate, mismatch note), design catalog
  version (set at generate, copied on clone, backfilled), stage-A `catalog` key.
- Task 2 — `Intel Setting Item` (P2P 16, O2C 16; every candidate field exists on v16), `Intel Setting Choice`,
  `catalog/settings.py` (inventory, origin, gate effect, drafted choices, validation), §5 builder
  (`catalog/doc_sections.py`), APIs, clone copies choices as drafts.
- Task 3 — curated standard tests: P2P 20 (T-01, 02, 06, 09–11, 13–21 kept from Plan 12 drafts; T-22–26 new), O2C 16
  (T-01, 02, 07, 10–18 kept; T-19–22 new); drafted rows not curated retired (P2P T-03–05, 07, 08, 12; O2C T-03–06, 08,
  09). Every curated variant has a standard test.
- Task 4 — `Intel Output Item`, `Intel Integration`, `Intel Migration Entity`, `Intel Migration Entity Template`
  (`register/inventories.py`), migration seeds (9 entities per cycle), §9–11 builders and PDF, APIs, stage-B rows.
- Task 5 — `SNAPSHOT_SCHEMA = 5`; page `CatalogInventories.vue` (`/intel/design/:map/inventories`, own-root scroll) with
  `SettingsInventory`, `OutputInventory`, `IntegrationRegister`, `MigrationPlan`; `data/catalog.js`; §5 and §9–11 in
  the document view; catalog chips on the home page; *New output / integration / migration* on the register.
- Task 6 — `demo/catalog_demo.py`; Trading P2P A v3.1 / B v1.3 and O2C A v1.2 / B v1.2 signed at schema 5.

#### 4.11.3 Rulings

(The plan's R88–R95 collided with Plans 11–12; renumbered from R128. Each: what — why — cost if wrong.)

- R128 each design records its catalog version (`intel_catalog_version`: set at generate, copied on clone, backfilled on
  migrate) and the stage-A `catalog` key reads it, not the site's current catalog — why: a 16.2 release must not stale
  every signed A — cost if wrong: designs keep their old version until an explicit adopt (backlog).
- R129 curation writes the catalog columns of non-custom variants only (`update_modified=False`); catalog step titles
  are left as they are in 16.1 — why: titles feed rendered tests and signed snapshots — cost: none.
- R130 `build_snapshot(schema=None)` resolves `SNAPSHOT_SCHEMA` at call time — why: tests patch it — cost: none.
- R131 a setting choice freezes the recommendation when it is made; stage A signs the choice, the frozen recommendation
  and the reason, never the site's current value; drafted choices have no `decided_by` — why: a catalog change or a
  site edit must not move a signed A — cost: a later recommendation needs a new choice.
- R132 setting origin reuses the step-card field origin, plus "Configured via <Settings>" for the value; the gate effect
  is computed from every gate of the setting — why: one origin vocabulary — cost: none.
- R133 clone copies setting choices as unconfirmed drafts (retired settings skipped); outputs, integrations and
  migration rows are not cloned (re-draft them on the clone) — why: integration IDs and volumes belong to one client —
  cost: the consultant re-enters volumes and integrations on a clone.
- R134 curated tests carry their catalog `std_id` in the seed (new IDs taken from the series, then pinned); a cycle whose
  curated rows fail validation is not loaded; retiring a drafted row does not touch adopted instances — why: IDs stay
  stable across sites and releases — cost: a renumbering needs a new catalog version.
- R135 `{{setting:}}` placeholders only for Select / number settings; tick-box settings are phrased in fixed words —
  why: "Yes / No" values read badly inside a sentence — cost: none.
- R136 the catalog is seed JSON per ERPNext major; a site on another major loads nothing and shows "Catalog X is for
  ERPNext N; this site runs M" — why: settings and tests are checked against the meta of that major — cost: a v17
  site waits for a v17 catalog.
- R137 settings, migration entities and curated tests are checked against the site at load; a missing field / DocType /
  variant is skipped with a note, rows no longer seeded are retired (never deleted) — why: a site without an app still
  migrates — cost: a skipped row is visible only in the load result.
- R138 the §9 inventory is AUTO: `standard` and `origin` come from the site record, never from the caller; *Keep the
  standard ones* marks only Standard outputs Use; Configured and Custom wait for the consultant; New / Change need a
  requirement; Use / Not used need the record on the site — why: what the site has is fact, the decision is the
  consultant's — cost: none.
- R139 integration IDs `<CLIENT>-<CYCLE>-Inn` from the series, never deleted (status Dropped; only teardown and tests
  purge) and never reused; a row linked to a requirement without an I1 / I2 / M1 element is warned, not blocked; M1
  counts because an installed app (india_compliance e-invoice) is the integration — why: an integration can be agreed
  before its gap element is designed — cost: a missing element shows only as a warning.
- R140 webhook prefill shows the host only and only to builder roles; the owner as a team name (`owner_name`) is signed,
  the owner user is not — why: URLs carry tokens; users change — cost: none.
- R141 the migration template is derived from the site meta the way Data Import exports it (mandatory, links, rest;
  child columns "Label (Table)"; a repeated label falls back to the field name); `template_json` is refreshed on every
  save and never signed — why: the import file must match the site at go-live — cost: a meta change after B alters
  the template without a new B (by design).
- R142 schema 5: stage A adds `catalog` and `settings`, stage B adds `outputs`, `integrations` and `migration`, all on the
  Overall lane; schema 4 and older packs rebuild unchanged — why: these are whole-process decisions — cost: a lane
  owner does not see a lane-specific integration on their lane.
- R143 client views and the PDF show tick-box values as Yes / No and a gate that starts without a source document as
  "Created directly" (R95) — why: business language — cost: none.
- R144 backfill stamps every existing design with the catalog version, curated cycle or not; non-curated cycles show
  "not curated" — why: the version names the catalog the design was built against — cost: none.
- R145 demo: the plan's `po_required = Yes` and `over_billing_allowance = 0` equal the 16.1 recommendations, so they are
  reasoned confirmations; the three deviations are over-receipt 5 % (goods by weight), `so_required = No` and
  `dn_required = No` (counter sales) — why: a deviation must differ from OneBook — cost: none.
- R146 demo: the capex PO print (`Purchase Order - Capex`, built in Plan 12, Configured on the site) is recorded as New
  for DTC-P2P-R009; the capex spend report is New for DTC-P2P-R010 (not on the site); DTC-O2C-I02 has no requirement —
  why: they are new to the client's standard — cost: none.
- R147 the Custom Field origin test reads a user-made Custom Field already on the site (skips when there is none):
  inserting one in a test runs DDL, which commits — cost: the test depends on demo data.

#### 4.11.4 Open points

- Outputs, integrations and migration rows are not copied by clone (R133).
- ~~§9 in the client view lists every standard output kept~~: collapsed to a count per type (R157).
- The §5 rule texts from the step scan ("… not required … (currently: No)") describe the site, not the client's choice.
- A catalog adopt (move a design to a newer catalog version) is backlog.

#### 4.11.5 Fix wave after review (2026-12-08)

The Plan 13 review raised five issues and a set of minors. As fixed:

- **Shared settings (I1).** A Single settings field has one value per company: an Intel Setting Choice now carries
  `company`, and a second row for the same company + field is refused. Every cycle that lists the field shows the same
  choice ("shared with O2C"). Rows made before (one per design) stay; identical ones were folded by the patch
  `intel_shared_setting_choices`; disagreeing ones are a conflict that blocks stage A until a consultant keeps one
  ("Keep this for every cycle", `resolve_setting_conflict`). The demo kept Trading's P2P rows (over-receipt 5 %, strict
  3-way match), which re-signed Trading O2C A and B (demo-signed, v1.3).
- **Webhook prefill (I2).** A found webhook prefills `system = "External system (webhook)"` (editable) and the trigger in
  business words ("When a Sales Invoice is submitted"); the host goes to `source_host`, set by the server from the
  webhook, builder-only and never signed. Read roles get neither `source_ref` nor `source_host`.
- **Catalog version (I3).** The backfill is the one-time patch `intel_catalog_version_backfill`; a catalog load never
  stamps a design. A design made while no catalog matches the site records `none:<major>` and its A signs "no catalog
  for ERPNext <major>". `intel_catalog_version` is a protected map field.
- **No DDL in tests (I4).** Tests that need a user-made Custom Field write the row only (`design.testing.custom_field_row`,
  `db_insert`, no column, rolled back). `test_no_ddl` fails when a test module inserts or saves a Custom Field or
  DocType, or calls `create_custom_field(s)`. The orphan columns `intel_sc_probe` / `intel_test_field` were dropped and
  the Deleted Document rows of those test fields and `custom_rating_band` removed.
- **Curated ID collision (I5).** A curated standard-test ID that names another test on the site holds the whole cycle
  back: nothing is written or retired; the reason is logged and kept in Intel Settings `catalog_notes`, shown to
  builders on the catalog page until a clean load replaces it.

Rulings:

- R148 a setting choice is per company + field, not per design: a Single holds one value, so two designs cannot sign
  two values — cost: a cycle's choice can be edited from another cycle's page (shown as "shared with").
- R149 legacy per-design rows are not merged by guess: each design keeps signing its own row (signed A stays
  byte-identical); only rows equal in value, reason and recommendation fold; the rest block A until one is kept —
  cost: a consultant must resolve each conflict before the next A.
- R150 a shared choice is signed under this cycle's item key (`O2C:Stock Settings.…`), so the snapshot row format is
  unchanged — cost: the same choice appears under two keys across two packs.
- R151 resolving a conflict deletes the other rows (the decision moves to the kept row) — cost: the losing reason lives
  only in the signed packs that held it.
- R152 a webhook's host is a builder hint, never the system name: the signed B and the client document carry business
  words only — cost: the consultant names the system by hand.
- R153 `source_host` is derived by the server from `source_ref`, and `source_ref` must be a webhook of the design —
  cost: a webhook renamed later keeps the old reference.
- R154 the catalog backfill is a patch (runs once), and an unmatched catalog is an explicit `none:<major>` sentinel —
  cost: a design made before the catalog and never stamped stays unstamped (its A signs version null).
- R155 tests never run DDL; the guard is a static check of test modules (AST, not strings) — cost: a test reading a
  user-made field writes a row the meta sees but the table has no column for, so it never saves that DocType.
- R156 a curated collision skips the cycle whole (no partial load, no retire) and persists the note — cost: one bad ID
  holds back every curated test of the cycle until fixed.
- R157 the client §9 shows standard outputs kept as delivered as a count per type; New / Change / Not used are listed
  in full; a "New" use always reads origin New — cost: the client does not see which standard reports are kept.
- R158 `decided_by` is server-only: none on drafts, the session user when the chosen value changes, else unchanged —
  cost: a reason-only edit is not attributed.
- R159 read-only roles get business data only: migration templates as counts, no `owner_user` / `source_ref` /
  `source_host`, no AUTO site values in settings; the CSV template is a builder download for an entity of the design —
  cost: a reader cannot preview column names.
- R160 demo `force_resign` re-signs A and B even when current, but setup always refuses when the latest signed pack of a
  Trading design is not demo-signed; the demo only edits or confirms rows in its manifest — cost: a demo row someone
  else created is left undecided.
- R161 a catalog loader that fails is rolled back to its savepoint and noted; the other loaders still run — cost: a
  partial catalog is possible (the note says which part).
- R162 clone copies the source's shown choices (own or shared), skips fields the target company has decided, and keeps
  the source's recommendation — cost: a cloned design may show a recommendation older than the catalog.
- R144 is superseded by R154; R147 by R155.

Skipped: M10 (seed_drafts skipping curated cycles) — the library tests seed drafts on a cycle that also has curated rows;
left as is.

#### 4.11.6 Fix wave, round 2 (2026-12-08)

- R163 an integration's webhook host is read once, when the row is recorded from a webhook; later saves keep the stored
  host, so a webhook renamed or deleted later never blocks editing or dropping the row (N1) — cost: the stored host can
  be out of date.
- R164 `source_host`, `source_ref` and `owner_user` on Intel Integration are permlevel 1, read / write for Intel
  Consultant, Intel Senior Consultant and System Manager; desk and REST (`frappe.client.get`, `get_list`) no longer give
  them to approvers or analysts (N2) — cost: an Intel Senior Consultant without the Consultant role still has no
  level-0 access, so the level-1 rule only matters with it.
- R165 no unique index on (company, settings_doctype, fieldname): rows made before choices were shared may still
  disagree (R149), and a unique index would fail migrate on such a site. A plain index is added instead, and the
  one-choice check reads it `for update`, so two concurrent inserts cannot both pass — cost: relies on InnoDB gap locks
  (repeatable read).
- R166 conflicts ignore rows of archived designs; each conflict row names the design's latest signed A, and "Keep this
  for every cycle" asks for confirmation listing the other designs and the signed A each will leave (N-m1, N-m2) — cost:
  an archived design keeps its own disagreeing row.
- R167 `test_no_ddl` scans every test module of the app and also catches `sql_ddl` / `add_column` / `add_index` /
  `add_unique`, DDL in `frappe.db.sql`, `delete_doc("DocType" | "Custom Field")`, the keyword and variable forms of
  `get_doc`, and Property Setters on `fieldtype` / `length`. The workflow test skips when Purchase Order has no
  `workflow_state` field instead of creating one; the test Custom Field row is not mandatory (N-m5) — cost: the guard is
  static and can be fooled by indirection.
- R168 a design stamped `none:<major>` is not curated even after a matching catalog arrives: it shows "Built before
  OneBook catalog …" until an adopt flow exists (N-m6) — cost: no inventories for such a design.
- A seed test checks that a field listed by several cycles carries one recommendation (N-m4).

Skipped: re-homing shared rows when `delete_maps` purges a design (N-m1, second half) — the purge is a test and demo
teardown path; the cost is that a purged design's shared rows go and siblings' A go stale. N-m7 (host in the builder-only
found list) left as is. M10 / N-m9 accepted as before.

## 5. Later steps (outline)

- **Step 2 — HRMS:** install `hrms` on intel.localhost; cycles Hire-to-Pay and Expense;
  members/variants from §2; payroll accrual JE and bank payment via Header Link specs
  (Payroll Entry → Salary Slip, Salary Slip → Journal Entry reference). Demo: employees,
  structures, 6 payroll months, expense claims with planted bypasses.
- **Step 3 — Frappe CRM:** install `crm`; engine extension E3 (status-based cycles); cycles
  Lead management + Deal pipeline + hand-off to ERPNext Quotation (stub into O2C).
- **Step 4+:** Subcontracting, Assets, Project-to-Invoice, Service, POS, Record-to-Report,
  Quality, Drop-ship, Inter-company — catalogue-only where E1/E2 suffice.

## 6. Non-goals (unchanged)

Config generation from maps, AI document ingestion, collector/central deployment (option B),
legal e-sign — see the main design §2.
