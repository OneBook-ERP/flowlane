# Flowlane

Process discovery, design and sign-off for ERPNext implementations.

OneBook implements ERPNext. On every project the same work repeats: find out how the client's site and business
actually run, agree a to-be process, record what the standard product does not cover, decide how each gap is built,
get the client to sign, test it, and prove at the end that what was built is what was signed. Usually that lives in a
BRD, an FRD, a fit-gap sheet, a solution design, a UAT pack and a traceability matrix, all edited by hand and out of
step with each other and with the site.

Flowlane replaces those files with **one requirement model per client and business cycle**, built on what the client's
ERPNext site really contains. Its main module, **Process Intel**, reads the site (code, configuration and real
documents), draws each business cycle as a swimlane map, and lets the team design, register, sign, test and audit
against that map. The client document, the builder's specification, the UAT pack and the audit trail are generated
views of the same model, not separate files.

**Who uses it**

| Person | Uses Flowlane to |
|---|---|
| Consultant (business analyst) | Explore the client's cycles, pick standard paths, write requirements, propose fix types, prepare tests |
| Senior consultant | Approve or return each gap's fix type; T3 (custom code) always needs this approval |
| Client approvers | Sign the business content in two steps (scope and flow, then gaps and tests) and sign UAT results |
| Developer / builder | Build from the builder view: touch points, solution notes, tagged artefacts |
| Delivery lead / auditor | Check build completeness and trace each step to requirement, gap, artefact, test and result |

The method behind it is the approved
[OneBook Requirement & Solution Standard](docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md).

---

## Visual tour

The tour follows a consultant through one cycle, Procure to Pay (P2P), for the demo client *Demo Trading Co*.

### 1. Explore the client's cycles

Process Intel lists the business cycles it knows and draws each one from the site: every standard ERPNext path between
documents, the settings that open or close a path, the approvals and custom rules that apply, and the paths a custom
app adds. P2P and O2C carry the curated OneBook catalog; the other cycles are drawn from the site without curation.

![Process Intel home: one card per cycle, with the OneBook catalog version](docs/images/home.png)

Clicking a step opens its **step card**: who does it, which fields must be filled, which rules block the user, which
buttons lead to the next step, notifications and print formats. Every item is tagged *Standard*, *Configured* (made on
this site) or *Custom* (shipped by a non-standard app), with its source file and line or record.

![Explore P2P, open Purchase Order and read its step card](docs/images/gifs/explore-step-card.gif)

| P2P cycle map | Status-based cycle (Frappe CRM deals) |
|---|---|
| ![P2P cycle map](docs/images/cycle-p2p.png) | ![DEAL cycle drawn as a status pipeline](docs/images/cycle-deal.png) |

The **whole ERP map** shows which modules the site actually uses, how many documents each holds and where documents
hand off between modules.

![Whole ERP map](docs/images/landscape.png)

### 2. Design the to-be process (fit to standard)

A design starts from the standard cycle. The consultant ticks the standard paths this company uses; anything that
differs from standard is drawn in orange. Side tabs hold the register, business context, rules, roles, scope and
decisions of the design.

![P2P design for Demo Trading Co with the register panel for Purchase Order](docs/images/design-p2p.png)

![Step card for Purchase Order: roles, workflow, fields and their sources](docs/images/step-card.png)

### 3. Register requirements and gaps, with fix types

Each requirement has an ID (`DTC-P2P-R011`), a user story, a step code from the catalog (`P2P.04.01`), a MoSCoW
priority and a disposition (Fit, Config, Gap, Parked, Rejected). A requirement is delivered by **gap elements**, each
with a **fix type** from the standard's table (S0 standard … C3 custom field … X2 server script … X3 custom app code …
M1 marketplace app), an upgrade-safety tier T0–T3 and a size. The consultant ticks the business need and the step-card
evidence; Process Intel proposes the fix type and a senior consultant approves or returns it. Warnings flag a story
without a business reason, or Must items above 60 % of effort.

![Requirement register for P2P](docs/images/register.png)

![Open a requirement, then a gap element: business need, step-card evidence and the proposed fix type](docs/images/gifs/register-fix-type.gif)

*Draft from site* turns each step's non-standard customisations into proposed requirements, so a takeover project
starts from what is already on the site.

![Gap element form: business needs, evidence from the step card, proposed X2 · T2 · S](docs/images/gap-element.png)

### 4. Sign stage A, then stage B

Sign-off is in two steps. Each is a frozen, hashed **signed pack** with one signature per lane:

- **Stage A**, before the conference-room pilot: scope, standard flow, rules, roles, step cards, settings and business
  context.
- **Stage B**, after the pilot and on top of the current A: the requirement and gap register, acceptance tests,
  reports and prints, integrations and data migration.

B cannot be submitted while A has changed since signing, while an open requirement has no gap element, an element has
no approved fix type, or a Must requirement has no ready test. Every later change becomes a new version with a diff.

| Stage A pack | Stage B pack |
|---|---|
| ![Signed stage A pack](docs/images/pack-stage-a.png) | ![Signed stage B pack](docs/images/pack-stage-b.png) |

### 5. Acceptance tests

Tests are Gherkin scenarios: one per in-scope standard path (adopted from the OneBook standard test library), one per
requirement or gap, and negatives drawn from the blocking rules. Acceptance is defined as these tests passing.

![Acceptance tests for P2P](docs/images/acceptance-tests.png)

### 6. UAT run

A UAT run has a window, an environment, a business owner, entry and exit criteria (the automatic ones are checked
live) and one result per ready test, recorded by its tester. Fail and Blocked need a defect reference; an open P3 / P4
defect needs an exception the business owner accepts. The business owner signs the run; its hash binds the results to
the signed A and B.

![UAT run DTC-P2P-UAT1, signed](docs/images/uat-run.png)

### 7. Audit: build completeness and traceability

The audit view checks that every Must requirement has a test, every gap element has a build artefact and a test, every
ready test has a UAT result and every T3 element is approved. Build artefacts are found by their gap ID tag
(`DTC-P2P-R005-G1`) in the customisation or the custom-app code, or linked by hand. Customisations of the design's
steps that no gap element covers are listed as **Undocumented**: earlier work or scope creep, for review, not a fault.
The trace table runs from step to requirement, element, artefact, test, result and sign-off, and downloads as CSV.

![From the signed UAT run to the audit view](docs/images/gifs/uat-to-audit.gif)

![Audit view: build completeness, undocumented customisations, traceability](docs/images/audit.png)

### 8. OneBook catalog and inventories

For P2P and O2C the OneBook Standard Catalog (versioned per ERPNext major, currently 16.1) supplies curated paths,
standard tests and a **settings inventory**: each setting that changes the flow, its value on the site now, the
OneBook recommendation and the client's choice, with a reason whenever the choice differs. A setting holds one value
per company, so a choice is shared by every cycle that lists it ("shared with O2C"); if older designs disagree, stage A
is blocked until the consultant keeps one with *Keep this for every cycle*. The same page keeps the inventories of
**reports and prints**, **integrations** (a webhook found on the site is offered as a prefill in business words; its
host stays builder-side and is never signed) and **data migration** (source, volume, cleansing owner, cut-off, checks,
import columns and a CSV template per entity, downloadable by builders). A design built where no catalog matches the
site's ERPNext version says, and signs, "no catalog for ERPNext N".

![Settings, reports & prints, integrations and data migration](docs/images/gifs/catalog-inventories.gif)

| Settings (§5) | Reports & prints (§9) | Data migration (§11) |
|---|---|---|
| ![Settings inventory](docs/images/settings-inventory.png) | ![Outputs inventory](docs/images/outputs-inventory.png) | ![Migration plan](docs/images/migration-inventory.png) |

### 9. Client document and builder document

The cycle document has 16 sections: control, business context, scope, flow, step cards, settings, roles, register,
solution design, outputs, integrations, migration, tests, UAT, decisions and traceability. The **client view** shows
business content only, is pinned to a signed pack (or marked as a draft) and downloads as PDF. The **builder view** adds
the solution design per gap (touch points from the step card, approval, design notes), the decision log and
traceability. It is never signed.

![Client view section 7 (left) and builder view section 8 (right)](docs/images/client-vs-builder.png)

![O2C client view: settings that differ from the OneBook recommendation, with the client's reason](docs/images/o2c-client-settings.png)

In the client view, §9 lists new, changed and dropped reports and prints in full, and counts the standard ones kept as
delivered per type; §10 and §11 carry integrations and data migration in business words.

![O2C client view: reports and prints, integrations, data migration](docs/images/o2c-client-outputs.png)

---

## Features

**Process Intel** (`/flowlane/intel`)

- **Cycle explorer** for P2P (Procure to Pay), O2C (Order to Cash), MFG (Plan to Produce), INV (Inventory), HTP (Hire
  to Pay, payroll), EXP (Expense), LEAD (lead management) and DEAL (deal pipeline). HTP and EXP need `hrms`; LEAD and
  DEAL need Frappe `crm` and are drawn as status pipelines.
- **Whole ERP map**: modules in use, document counts and hand-offs between modules.
- **Step cards**: roles and workflow, fields (mandatory, conditional, defaults, changed properties), blocking rules
  from Python and JavaScript, buttons to the next step, notifications, assignments, prints, and every customisation
  with its source.
- **To-be designs** per company and cycle: standard paths, deviations, manual steps, rules, role matrix, scope,
  business context and decisions; clone to another company.
- **Requirement and gap register**: IDs, catalog step codes, MoSCoW, disposition, 18 fix types with tier and size,
  proposed fix type from business need and step-card evidence, senior approval, quality warnings, draft from site.
- **Two-step sign-off**: stage A and stage B signed packs, per-lane signatures, content hash, versions, diffs, PDF.
- **Acceptance tests** in Gherkin, a standard test library per cycle, negative tests from blocking rules.
- **UAT runs**: entry and exit criteria, tester results, defects, exceptions, evidence from real documents, a signed
  results hash.
- **Traceability and build completeness**: tagged build artefacts, undocumented customisations, trace table and CSV.
- **OneBook Standard Catalog** for P2P and O2C: curated paths, settings inventory with the client's choices (one
  value per company, shared across cycles, conflicts resolved before stage A), standard tests; what a catalog load
  skipped is shown to builders on the catalog page.
- **Inventories** of reports / prints / notifications, integrations and data-migration entities.
- **Views of one model**: client document (with PDF), builder document, UAT, audit.
- **Post-go-live governance** (checking real documents against the signed process, exceptions, audit reports) exists
  in the code but is **on hold** and not part of the current delivery.

**Process maps** (`/flowlane`, the original Flowlane module)

- Client workspace with a Process → Sub Process → Process Map hierarchy and As-Is / To-Be swimlane maps.
- Three ways to capture a map: guided wizard, Excel-like table (paste, `.xlsx` import / export, an AI paste format) and
  a live-generated swimlane diagram (PNG / JPEG / SVG / PDF export, bulk ZIP or combined PDF per client).
- A process catalog of 13 ERPNext modules to seed a new client; pain points per step; a Desk workspace for oversight.

## How Process Intel reads a site

Process Intel never imports or runs the client's code. It reads four sources:

1. **Code** of every installed app. Python is parsed with `ast` (document mappers, documents built in code, hooks,
   overrides, blocking rules); form JavaScript is parsed with acorn in a `node` subprocess (buttons, field rules).
2. **Site configuration** from the database: permissions, workflows, settings that switch paths, custom fields,
   property setters, scripts, notifications, print formats.
3. **The Intel catalogue** seeded by this app: which documents make up each cycle, named paths, step codes and the
   OneBook Standard Catalog.
4. **Real documents**: links between documents, used for statistics and as UAT evidence.

Details per source and per feature: [`flowlane/intel/README.md`](flowlane/intel/README.md).

## Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch version-16
bench install-app flowlane
```

Master and reference data (node types, lane roles, value streams, industry verticals, ERPNext modules, the process
catalog, the Desk workspace, the Intel catalogue and the OneBook catalog) seed automatically and idempotently on
install and on every `bench migrate` (see `flowlane/setup.py` and `flowlane/intel/setup.py`). Process Intel needs
ERPNext; `hrms` and `crm` add their cycles when installed. The code scan runs after every migrate and from the
*Re-scan* button on `/flowlane/intel`.

Step cards read form JavaScript with `node` and acorn. On benches whose workers run without the nvm `PATH`, point the
site at the node binary:

```bash
bench --site $SITE set-config flowlane_node_path /path/to/node
```

Users need one of the roles *Intel Consultant*, *Intel Senior Consultant* or *Intel Approver* (or System Manager).

### Demo data

The screenshots above come from the demo data. To build it on a test site (never on a client site):

```bash
bench --site $SITE execute flowlane.intel.demo.generate.run
bench --site $SITE execute flowlane.intel.demo.stepcard_demo.setup
bench --site $SITE execute flowlane.intel.demo.register_demo.setup
bench --site $SITE execute flowlane.intel.demo.acceptance_demo.setup
bench --site $SITE execute flowlane.intel.demo.catalog_demo.setup
```

Each demo module has a matching `teardown`. [`flowlane/intel/README.md`](flowlane/intel/README.md) describes what each
step creates.

## Development

```bash
cd apps/flowlane/frontend
yarn install
yarn dev      # local dev server
yarn build    # production build served at /flowlane
```

Stack: Frappe (Python / MariaDB) backend; a Vue 3 + frappe-ui + Tailwind single-page app served at `/flowlane` (not
inside Desk, see [`frontend/CONVENTIONS.md`](frontend/CONVENTIONS.md)); diagrams are SVG from pure layout code, with no
diagramming library.

## Tests

```bash
cd apps/flowlane/frontend && yarn test          # vitest: diagram engines, store, import / export
bench --site $SITE run-tests --app flowlane     # backend tests, Process Intel tests sit next to each package
```

Run the backend suite on a test site, not a client site. Tests must not run DDL (inserting a Custom Field or DocType
commits on MariaDB): use `flowlane.intel.design.testing.custom_field_row` to fake a user-made field, row only.
`flowlane/intel/test_no_ddl.py` fails the suite when a test module does DDL.

## Status and roadmap

Process Intel is built through Plan 13: step cards, the requirement register with two-step sign-off, acceptance tests
with UAT and traceability, and the OneBook catalog with its inventories. What is built, the rulings taken and the open
points are recorded in the [cycle roadmap](docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md). The
original process-mapping backlog is in [ROADMAP.md](ROADMAP.md).

## Documentation

- [`flowlane/intel/README.md`](flowlane/intel/README.md): how Process Intel reads a site, and each feature in depth.
- [OneBook Requirement & Solution Standard](docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md): the
  method (document sections, fix types, IDs, two-step sign-off).
- [Process Intel design](docs/superpowers/specs/2026-11-27-process-intel-design.md) and
  [cycle roadmap](docs/superpowers/specs/2026-11-28-process-intel-cycle-roadmap.md).
- [`frontend/CONVENTIONS.md`](frontend/CONVENTIONS.md): frontend architecture (routes, store, components, export).
- [CONTRIBUTING.md](CONTRIBUTING.md): conventions and workflow.

## Contributing

This app uses `pre-commit` for formatting and linting:

```bash
cd apps/flowlane
pre-commit install
```

Configured tools: ruff, eslint, prettier, pyupgrade. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow.

## License

agpl-3.0
