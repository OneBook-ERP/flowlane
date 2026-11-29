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
| 30 | **Lead management** | CRM Lead → assignment → status flow → convert to Deal + Contact + Organization | step 3 |
| 31 | **Deal pipeline** | CRM Deal Qualification → Demo → Proposal → Negotiation → Won / Lost (SLA) | step 3 |
| 32 | CRM → ERPNext | Deal Won → Customer + Quotation → joins O2C | step 3 |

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
  status changes from Intel Event `State Changed` / Version diffs. Not needed for steps 1–2.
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
