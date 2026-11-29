# Process Intel — Plan 8: HRMS (Hire-to-Pay + Expense)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Payroll (`HTP`, Hire-to-Pay) and Expense (`EXP`) work end to end (explore → design → sign → govern) on intel.localhost with the `hrms` app installed.

**Architecture:** Catalogue data on the existing engine (E1 sub-types, E2 header links, Payment Reference specs, Plan 7 Code edges). Engine changes only where HRMS needs them (Journal Entry Account references, Payment Entry party_type Employee).

**Tech Stack:** Frappe/ERPNext/HRMS v16.

**Spec:** `docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md` §2 (#23, #24), §5 Step 2. Verified against `apps/hrms` version-16 source (2026-11-29):
- Salary Slip header `payroll_entry` ← Payroll Entry (`create_salary_slips`, hand-built via `frappe.get_doc(args)`).
- Accrual and bank Journal Entries carry `Journal Entry Account.reference_type = "Payroll Entry"`, `reference_name` (`make_accrual_jv_entry`, `make_bank_entry`); voucher_type `Journal Entry` (accrual) vs `Bank Entry` (payment).
- Expense Claim / Employee Advance payments: Payment Entry with `Payment Entry Reference.reference_doctype ∈ {Expense Claim, Employee Advance}`, party_type `Employee` (`hrms.overrides.employee_payment_entry.get_payment_entry_for_employee`).
- Advance adjusted in claim: `Expense Claim Advance.employee_advance` (child link).
- Advance return: `employee_advance.make_return_entry` → Journal Entry (reference_type Employee Advance).

## Global Constraints

- Branch `feat/process-intel`; plain commits, NO Co-Authored-By / session trailers; stage explicit paths; no push.
- Install `hrms` on **intel.localhost only** (`bench --site intel.localhost install-app hrms`); never other sites.
- Node ids per Plan 6 (`DocType·value`); R18 matching (from node, to node, kind) unchanged.
- P2P / O2C / MFG / INV numbers must not change: after each task `run_extraction()`, `run_mining(full=True)`, `verify()` → ok True for all cycles.
- Payment Entry belongs to exactly one cycle (R30): add `("EXP", "Payment Entry"): {"party_type": "Employee"}` to `MEMBER_FILTERS`.
- Demo data only for Demo Trading Co / Demo Retail Co; tests use `_Test Intel Co` helpers.

## Review Focus

1. **Journal Entry referencing two Payroll Entries / mixed reference types** → one Doc Link per (JE, reference) pair, no crash. T1 `test_je_multi_reference`.
2. **Salary Slip without payroll_entry** (created directly) → case starts at Salary Slip, path exception only if "Direct salary slip" not designed. T3 `test_direct_slip_flagged`.
3. **Payment Entry to an Employee with no reference** (on-account) → member of EXP via party_type but no link; orphan rule as other cycles. T1 `test_employee_pe_no_reference`.
4. **HRMS not installed** (other site, tests on clean site) → HTP/EXP cycles seeded but members missing; explorer shows "app not installed", extraction Done. T1 `test_cycle_members_missing_app`.
5. **Expense Claim approval_status (field, not Workflow)** → approval check uses the demo Workflow when present; without a Workflow, approval check is skipped with a note (no false exceptions). T2 `test_exp_approval_without_workflow`.

---

### Task 1: Install HRMS, catalogue and link specs

**Files:** `flowlane/intel/catalog/seed/cycles.json` (+ HTP, EXP), `seed/link_specs.json`, `flowlane/intel/nodes.py` (MEMBER_FILTERS), Payment Reference allowed reference doctypes (wherever P2P/O2C limit them — add Expense Claim, Employee Advance), tests `catalog/test_hrms_catalog.py`, extend `govern/test_links.py`.

- HTP members (lane hint): Salary Structure Assignment (HR, start), Additional Salary (HR, start), Payroll Entry (HR, start, **anchor**), Salary Slip (HR), Journal Entry · Journal Entry (Accounts), Journal Entry · Bank Entry (Accounts, end). Discriminator Journal Entry `voucher_type`.
- EXP members: Employee Advance (Employee, start), Expense Claim (Employee, start, **anchor**), Payment Entry (Accounts, end, party_type Employee), Journal Entry · Bank Entry (Accounts, end), Journal Entry · Journal Entry (Accounts).
- Link specs: Header Link Salary Slip.payroll_entry ← Payroll Entry; Payment Reference on Journal Entry Account (`reference_type` / `reference_name`) for Payroll Entry, Employee Advance, Expense Claim; Payment Reference on Payment Entry Reference for Expense Claim, Employee Advance; Link Field Expense Claim Advance.employee_advance (Employee Advance → Expense Claim); Additional Salary → Salary Slip via `Salary Detail.additional_salary` if present in v16 JSON (verify).
- [ ] install hrms → tests (`test_htp_exp_seeded`, `test_je_multi_reference`, `test_employee_pe_no_reference`, `test_cycle_members_missing_app`, `test_htp_edges_extracted` (PE→SS Header Link, PE→JE·Journal Entry, PE→JE·Bank Entry)) → implement → migrate → re-extract → pass → commit `feat(intel): payroll and expense cycle catalogue`.

### Task 2: Variants, gates, phrases

**Files:** `seed/variants_htp.json`, `seed/variants_exp.json`, gates/phrases seed; tests `catalog/test_variants_hrms.py`.

- HTP variants: Standard payroll (Payroll Entry → Salary Slip → accrual JE → bank JE; default); Additional salary (Additional Salary → Salary Slip); Direct salary slip (new → Salary Slip); Manual bank payment (new → JE·Bank Entry); Cancel & amend.
- EXP variants: Claim and reimburse (Expense Claim → Payment Entry; default); Advance then claim (Employee Advance → Payment Entry, Employee Advance → Expense Claim); Advance return (Employee Advance → JE); Claim paid by journal (Expense Claim → JE·Bank Entry); Cancel & amend.
- Gates: only where a real settings field switches an edge (check Payroll Settings / HR Settings v16 JSON); none is acceptable — record a ruling.
- [ ] tests (`test_htp_variants_seeded` (5, one default), `test_exp_variants_seeded` (5), `test_hrms_steps_available`, `test_exp_approval_without_workflow`) → implement → pass → screenshots `/flowlane/intel/cycle/HTP`, `/EXP` → commit `feat(intel): payroll and expense variants`.

### Task 3: Demo data, designs, packs, verify

**Files:** `flowlane/intel/demo/{chains_hrms.py, generate.py, ground_truth.py, verify.py}`; test `demo/test_generate_small.py` (+ HTP/EXP small N).

- Setup per company: holiday list, 12 employees (with users for 3: an HR user "Hema", an employee claimant "Ravi", and Accounts user already in demo), salary components (Basic, HRA, PF deduction), one salary structure + assignments, payroll payable account, expense claim types with accounts, Workflow "Intel Expense Approval" on Expense Claim (Draft → Approved by Expense Approver).
- Payroll: 6 monthly Payroll Entries (Jun–Nov 2026) per company → slips submitted → accrual JE → bank JE. Planted: Trading 2 direct salary slips (path; not designed in Trading), Retail 3 bank JEs submitted by Hema/HR lane (role).
- Expense: ~60 claims per company over the window: 70% claim → PE, 20% advance → PE → claim, 10% claim → JE·Bank Entry. Planted: 4 claims paid while Workflow state ≠ Approved (approval), Retail designs exclude "Claim paid by journal" (path).
- Designs + signed packs per company per cycle (back-dated effective_from, version ordering as Plan 6); ground truth by names; `run(cycles=("HTP","EXP"))` does not duplicate other cycles.
- [ ] small-N test → generate → run_mining(full) → verify ok for all six cycles (paste) → screenshots explorer/design/pack/govern for HTP and EXP → commit `feat(intel): payroll and expense demo data`.

### Task 4: Docs

- `flowlane/intel/README.md`: list cycles incl. HTP/EXP and the HRMS link specs; roadmap §2 statuses ✅ for #23/#24, §4.x as-built notes for HRMS.
- [ ] commit `docs(intel): payroll and expense cycles`.
