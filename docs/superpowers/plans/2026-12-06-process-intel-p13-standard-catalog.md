# Process Intel — Plan 13: OneBook Standard Catalog for P2P and O2C

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every P2P and O2C design starts from the **OneBook Standard Catalog**, a versioned per-ERPNext-major body of content that every pack records. The catalog covers:

- curated variants with when-to-use guidance;
- a curated standard test library;
- a settings inventory for §5 (which setting changes the flow, the recommended value, and the client's choice with a reason);
- inventories and entry forms for §9 (reports, prints, notifications: standard vs new), §10 (integrations register) and §11 (data migration entities, each with an AUTO template built from the DocType schema).

Depth before breadth applies: only P2P and O2C are curated. Other cycles keep their seeded variants and show "Catalog not curated for this cycle".

**Architecture:**
- **Seed data:** content lives in `flowlane/intel/catalog/seed/onebook/` JSON, versioned by `catalog.json` (`{"version": "16.1", "erpnext_major": 16}`) and loaded by `catalog/onebook.py` on migrate. It is append-only: rows are keyed and never reused, only retired.
- **Catalog DocTypes:** Intel Catalog Version, Intel Setting Item and Intel Migration Entity Template.
- **Per-design DocTypes:** Intel Setting Choice, Intel Output Item, Intel Integration and Intel Migration Entity.
- **Snapshot schema 5:**
  - stage A adds `catalog` and `settings`;
  - stage B adds `outputs`, `integrations` and `migration`.
- **Section builders:** §5 is replaced, and §9, §10 and §11 are registered.
- **No governance code is touched.**

**Tech Stack:** Frappe/ERPNext v16 (with india_compliance on intel.localhost), Vue 3 + frappe-ui, vitest.

**Spec:**
- Standard: `docs/superpowers/specs/2026-12-06-onebook-requirement-standard.md` §2.2 (catalog versioned per ERPNext major; Process Intel variants are the seed), §3 (sections 5, 9, 10, 11), §7 (rows 5, 9–11) and §8 (depth over breadth; AUTO output is a draft that consultants prune). Research: Part A §6, Part B B1.3.
- From Plan 11, used verbatim:
  - DocTypes and fields: Intel Catalog Step (`step_code`, `catalog_version`), Intel Requirement (`req_id`, `step_code`), Intel Gap (`gap_id`, `fix_type`).
  - Snapshot and sign-off: `snapshot.SINCE_SCHEMA`, `snapshot.SNAPSHOT_SCHEMA`, `stages.STAGE_SECTIONS`.
  - Views and IDs: `sections.BUILDERS`, `sections.VIEW_SECTIONS`, `document.document_model`, `ids.client_code`, the purge flag `intel_register_purge`.
- From Plan 12, used verbatim: Intel Standard Test (`std_id`, `variant`, `scenario_template`, `expected_chain`, `negative`, `source = Curated`, `retired`, `catalog_version`), `library.seed_drafts`, `library.render_template` placeholders `{{setting:…}}` / `{{mandatory:…}}` / `{{step:…}}`, `library.adopt`, Intel Build Artefact.
- From Plan 10: `card.get_card(doctype)` (`print_formats`, `notifications`, `webhooks`) and `graph/site_config._current_value`.
- Rulings R88–R95 go to roadmap §4.11 (Task 6).

## Global Constraints

- **Git:** branch `feat/process-intel`; plain commits, NO Co-Authored-By / session trailers; stage explicit paths; no push.
- **Site and tests:** intel.localhost only. Tests use `_Test Intel Co` helpers (`IntelDesignTestCase.make_design`, `PackTestCase`) and never commit. Demo data goes to Demo Trading Co, plus Demo Retail Co settings choices (cheap).
- **Packs:** existing signed-pack `content_hash` never changes. Schema 1–4 snapshots build and slice exactly as before; only schema 5 emits `catalog`, `settings`, `outputs`, `integrations` and `migration`. Every stored pack re-hashes to its hash.
- **Governance is on hold.** No change to mining, cases, checks, stats or seeded variant steps of any cycle: curation adds descriptive fields only, and `Intel Variant Step` rows are unchanged. After each backend task, run `run_extraction()`, `run_mining(full=True)`, `verify()`. The result must be ok True with P2P 240/108, O2C 330/72, MFG 160/3, INV 248/30, HTP 38/8, EXP 120/10, LEAD 160/4, DEAL 100/9, identical to before.
- **Seed checks:**
  - Every seeded setting field and migration template DocType is checked against `frappe.get_meta` at seed. Missing ones are skipped with a note in the seed result, never an error.
  - Catalog content is loaded only when `erpnext_major` matches the site's ERPNext major. On a mismatch, designs show "Catalog 16.x is for ERPNext 16; this site runs <n>".
- **Catalog edits:** catalog content is edited only as seed JSON, in the repo. Sites never edit catalog rows; designs make choices.
- **UI:** Intel pages scroll inside their own root div (`h-full overflow-y-auto`).

## Review Focus

1. **Packs record the catalog version.** A new stage-A pack's snapshot holds `catalog: {version: "16.1", erpnext_major: 16}`. Schema-4 and older packs re-hash unchanged. A pack signed under catalog 16.1 still reads 16.1 after the seed bumps to 16.2. T1 `test_pack_records_catalog_version`.
2. **The settings inventory is real.** Every non-retired P2P/O2C Intel Setting Item names a field that exists on the v16 site meta, and its `recommended_value` is one of the field's options (Select) or 0/1 (Check). A seed row naming a missing field is skipped with a note. T2 `test_setting_items_exist_on_site`.
3. **A deviation needs a reason.** Saving an Intel Setting Choice whose `chosen_value` differs from `recommended_value` throws without a `reason`. The current site value is read, not stored as a choice. Stage-A snapshot `settings` holds `{setting, chosen_value, recommended_value, reason}` and no current value (a site change does not move the hash). T2 `test_setting_choice_needs_reason`.
4. **The migration template comes from the schema.** For Supplier, the AUTO template lists mandatory fields first, then the link fields with their target DocTypes, then the other data fields. It excludes layout, read-only-without-default and `is_virtual` fields, and lists child tables separately. Column labels match Data Import's (`label` and `fieldname`). A Custom Field the site added appears and is tagged Configured. T4 `test_migration_template_from_meta`.
5. **Every curated variant has a standard test.** Every curated P2P/O2C variant has at least one non-retired Curated standard test. Each placeholder in every Curated template resolves on intel.localhost: `render_template` returns `missing == []`. Curated IDs kept from Plan 12 drafts are unchanged. T3 `test_every_curated_variant_has_standard_test`.

---

### Task 1: Catalog versioning and curated P2P/O2C variants

**Files:**
- Create:
  - `flowlane/flowlane_intel/doctype/intel_catalog_version/`
  - `flowlane/intel/catalog/onebook.py`
  - `flowlane/intel/catalog/seed/onebook/{catalog.json, variants_p2p.json, variants_o2c.json}`
  - test `flowlane/intel/catalog/test_onebook.py`
- Modify:
  - `intel_variant.json` (+ `catalog_version` Data, `curated` Check, `when_to_use` Small Text, `recommendation` Select `Recommended|Supported|Discouraged`, `typical_settings` Small Text)
  - `catalog/seed.py` (call `onebook.ensure_onebook_catalog()` after `ensure_catalog`)
  - `signoff/snapshot.py` (`SINCE_SCHEMA["catalog"] = 5`, stage-A `catalog` key)
  - `api/design.py` (`get_design` returns `catalog` info + mismatch note)

**Interfaces:**
- **Intel Catalog Version** (autoname `field:version`): `version` ("16.1"), `erpnext_major` (Int), `status` (Select `Draft|Released|Retired`), `released_on` (Date), `notes` (Small Text), `cycles` (Small Text; "P2P, O2C").
- **Catalog functions:**
  - `onebook.catalog_info() -> dict(version, erpnext_major, site_major, match: bool)`. `site_major` is read from `erpnext.__version__`.
  - `onebook.ensure_onebook_catalog() -> dict(version, variants, settings, tests, migration, skipped: list[str])`. It is idempotent.
- **Curation rules:**
  - Curated fields are written onto the existing Intel Variant rows matched by `{cycle}-{variant_name}`. Steps are never touched.
  - A curated variant missing on the site is reported in `skipped`.
  - Intel Catalog Step rows of P2P/O2C get `catalog_version` and, where the seed gives one, a curated `subprocess_title` / `title`. Codes are never changed (Plan 11 R68).
- **Curation content:**
  - P2P: all 13 seeded variants. Standard, Quotation-led, RFQ-led and Direct PO are Recommended; Skip receipt and Direct invoice are Discouraged and the `when_to_use` names the control lost.
  - O2C: all 10 seeded variants. Invoice before delivery and Direct invoice are Supported/Discouraged with reasons.
- **Snapshot:** stage A `catalog: {version, erpnext_major}` (schema ≥ 5). `SNAPSHOT_SCHEMA = 5` is set in Task 5, once all schema-5 keys exist. Until then the key is built only when schema 5 is requested, so `test_pack_records_catalog_version` submits with `snapshot.SNAPSHOT_SCHEMA` patched to 5 (`unittest.mock.patch`), and Task 5 re-runs it unpatched.

**Steps:**
- [ ] Write failing tests:
  - `test_catalog_version_seeded_once`
  - `test_curated_fields_only_steps_untouched` (variant step rows and Intel Transition links identical before and after)
  - `test_major_mismatch_note` (monkeypatched site major 15 → `match False`, no curated content loaded)
  - `test_pack_records_catalog_version`
  - `test_older_schemas_unchanged` (every stored pack re-hashes)
- [ ] Implement → migrate → pass → verify unchanged.
- [ ] Commit `feat(intel): versioned OneBook catalog with curated P2P and O2C variants`.

### Task 2: Settings inventory (§5) and per-design choices

**Files:**
- Create:
  - `flowlane/flowlane_intel/doctype/intel_setting_item/`
  - `flowlane/flowlane_intel/doctype/intel_setting_choice/`
  - `flowlane/intel/catalog/seed/onebook/{settings_p2p.json, settings_o2c.json}`
  - `flowlane/intel/catalog/settings.py`
  - test `flowlane/intel/catalog/test_settings.py`
- Modify:
  - `signoff/snapshot.py` (`SINCE_SCHEMA["settings"] = 5`, stage-A `settings` key, lanes: Overall)
  - `signoff/diff.py` (`settings` keyed `("setting",)`)
  - `register/sections.py` (`BUILDERS["settings"]` replaced: rules, gates and the inventory)
  - `api/register.py` (setting endpoints)

**Interfaces:**
- **Intel Setting Item** (autoname `field:setting_key`, value `<cycle>:<Settings DocType>.<field>`):
  - `setting_key`, `cycle`, `settings_doctype`, `fieldname`, `label`;
  - `flow_effect` (Small Text: how it changes the flow, in business words);
  - `step_codes` (Small Text JSON), `gate` (Link Intel Setting Gate, optional);
  - `recommended_value`, `recommendation_reason`;
  - `catalog_version`, `retired`, `sequence`.
- **Seed content (R89):** about 15 P2P and about 15 O2C items. During implementation, each item is verified on intel.localhost meta; rows that do not exist are dropped from the JSON, and the dropped ones are listed in the commit body. Candidates:
  - **Buying Settings:** `po_required`, `pr_required`, `maintain_same_rate`, `allow_multiple_items`, `supp_master_name`, `buying_price_list`, `bill_for_rejected_quantity_in_purchase_invoice`, `set_landed_cost_based_on_purchase_invoice_rate`.
  - **Selling Settings:** `so_required`, `dn_required`, `cust_master_name`, `selling_price_list`, `maintain_same_sales_rate`, `allow_against_multiple_purchase_orders`, `allow_multiple_items`.
  - **Accounts Settings:** `check_supplier_invoice_uniqueness`, `over_billing_allowance`, `role_allowed_to_over_bill`, `credit_controller`, `make_payment_via_journal_entry`, `unlink_payment_on_cancellation_of_invoice`.
  - **Stock Settings:** `over_delivery_receipt_allowance`, `role_allowed_to_over_deliver_receive`, `allow_negative_stock`, `valuation_method`, `auto_insert_price_list_rate_if_missing`.
  - The four existing Intel Setting Gate rows (`po_required`, `pr_required`, `so_required`, `dn_required`) link through `gate`.
- **Intel Setting Choice:**
  - `process_map` (Link), `setting_item` (Link Intel Setting Item);
  - `chosen_value`, `reason` (Small Text; reqd when chosen ≠ recommended);
  - `decided_by` (Link User), `client_confirmed` (Check).
  - Unique `(process_map, setting_item)`.
- **Settings functions:**
  - `settings.inventory(map) -> list[dict(setting_key, label, flow_effect, step_codes, current_value, recommended_value, chosen_value, reason, deviates: bool, gate_effect)]`. It is AUTO (current value via `site_config._current_value`) plus the consultant's recommendation and the client's choice.
  - `settings.draft_choices(map) -> int` creates choices equal to recommended for unset items (idempotent).
  - `settings.check_choice(item, chosen, reason)` is pure and raises when a reason is missing on a deviation or when the value is not among the field's options.
- **Snapshot:** stage A `settings: [{setting, chosen_value, recommended_value, reason}]`, with `setting` = `setting_key`. There is no current value and no user.
- **Placeholder wiring:** Plan 12's `{{setting:…}}` placeholder now resolves to `chosen_value` first.
- **APIs:** `api/register.get_settings(map)`, `save_setting_choice(doc)`, `draft_setting_choices(map)`.

**Steps:**
- [ ] Write failing tests:
  - `test_setting_items_exist_on_site`
  - `test_missing_setting_field_skipped_with_note`
  - `test_setting_choice_needs_reason`
  - `test_inventory_reads_current_value`
  - `test_snapshot_settings_without_current_value`
  - `test_gate_linked_items_show_effect`
- [ ] Implement → seed → pass → verify unchanged.
- [ ] Commit `feat(intel): settings inventory and client choices`.

### Task 3: Curated standard test library for P2P and O2C

**Files:**
- Create:
  - `flowlane/intel/catalog/seed/onebook/{standard_tests_p2p.json, standard_tests_o2c.json}`
  - test `flowlane/intel/catalog/test_standard_tests.py`
- Modify:
  - `flowlane/intel/acceptance/library.py` (+ `load_curated(rows) -> dict(created, updated, retired)`)
  - `catalog/onebook.py` (call it)

**Interfaces and content:**
- **Export step:** export the Plan 12 drafted library of intel.localhost (`library.seed_drafts("P2P")`, `("O2C")`) to JSON with its `std_id`s, then curate in place:
  - business wording;
  - concrete test data (Demo masters named generically: "a stock item", "a supplier with credit days 30");
  - one happy path per variant;
  - negatives for the blocking rules that matter (P2P: supplier on hold, PI over-billing beyond allowance, duplicate supplier invoice no.; O2C: credit limit exceeded, delivery beyond SO qty, invoice without DN when `dn_required`).
- **Size:** about 20 P2P and about 16 O2C tests.
- **Load rules:** rows load as `source = Curated` with `catalog_version`. Drafted rows not in the curated file are `retired` (IDs never reused). New curated rows take `library.next_std_id`. A curated row may name `{{setting:…}}` placeholders only for settings that exist in the settings inventory.
- **Pure check:** `library.validate_curated(rows, variants, setting_keys) -> list[str]` (unknown variant, unknown setting placeholder, invalid Gherkin via `gherkin.parse`, duplicate `std_id`).

**Steps:**
- [ ] Write failing tests:
  - `test_every_curated_variant_has_standard_test`
  - `test_curated_ids_kept_from_drafts`
  - `test_validate_curated_rejects_unknown_setting`
  - `test_drafted_not_in_curated_retired`
- [ ] Load → pass.
- [ ] Commit `feat(intel): curated standard tests for P2P and O2C`.

### Task 4: Inventories and entry forms: §9 outputs, §10 integrations, §11 data migration

**Files:**
- Create:
  - `flowlane/flowlane_intel/doctype/{intel_output_item, intel_integration, intel_migration_entity, intel_migration_entity_template}/`
  - `flowlane/intel/catalog/seed/onebook/{migration_p2p.json, migration_o2c.json}`
  - `flowlane/intel/register/inventories.py`
  - test `flowlane/intel/register/test_inventories.py`
- Modify:
  - `register/sections.py` (`BUILDERS["outputs"]`, `["integrations"]`, `["migration"]`)
  - `signoff/snapshot.py` (`SINCE_SCHEMA` `outputs` / `integrations` / `migration` = 5; stage-B keys; lanes Overall)
  - `signoff/diff.py`
  - `api/register.py`

**Interfaces:**
- **Intel Output Item (§9):**
  - `process_map`, `output_type` (Select `Report|Print Format|Notification|Dashboard|Email Template`), `ref_name` (Data);
  - `standard` (Check, read-only, AUTO), `use` (Select `Use|Not used|New|Change`);
  - `step_code`, `requirement` (Link Intel Requirement; required when `use` is New/Change), `notes`.
  - `inventories.output_inventory(map) -> list[dict]` is AUTO and read-only:
    - standard Reports (`is_standard = "Yes"`, `ref_doctype` in the design's step DocTypes);
    - Print Formats, Notifications and Webhook-less alerts from `card.get_card(doctype)` with origin;
    - each row merged with saved choices.
  - `inventories.draft_outputs(map) -> int` saves inventory rows as `use = Use` for standard items (idempotent).
- **Intel Integration (§10)** (autoname `field:int_id`):
  - `int_id` = `<CLIENT>-<CYCLE>-I<nn>` from the series, never reused;
  - `process_map`, `direction` (Select `Inbound|Outbound|Both`), `system`, `trigger`, `payload`, `frequency`, `error_handling`;
  - `owner_user` (Link User), `owner_name` (client-side owner, Data);
  - `step_code`, `requirement` (Link), `status` (Select `Proposed|Agreed|Dropped`).
  - AUTO prefill comes from `inventories.webhook_integrations(map)` (Webhooks on step DocTypes, host only, as Plan 10).
  - A row with `requirement` must have a gap element whose `fix_type` is `I1` or `I2` (warning, not block).
- **Intel Migration Entity Template (catalog):** `cycle`, `entity` (Link DocType), `sequence`, `why`, `default_method` (Select `D1|D2`), `catalog_version`, `retired`.
  - Seeds:
    - P2P: Supplier Group, Supplier, Address, Contact, Item Group, Item, Item Price (buying), open Purchase Orders, opening Purchase Invoices.
    - O2C: Customer Group, Territory, Customer, Address, Contact, Item, Item Price (selling), open Sales Orders, opening Sales Invoices.
  - Each seed is verified as an existing DocType.
- **Intel Migration Entity (per design):**
  - `process_map`, `entity` (Link DocType), `source_system`, `volume` (Int);
  - `template_json` (Long Text, AUTO), `cleansing_owner` (Data), `cut_off` (Data), `checks` (Small Text);
  - `method` (Select `D1|D2`), `requirement` (Link; required when `method` = D2).
- **Migration template functions (pure over meta):**
  - `inventories.migration_template(doctype) -> dict(columns: [{fieldname, label, fieldtype, reqd, options, origin}], child_tables: {table_field: [columns]})`.
  - Column order: mandatory, then link, then other data fields. Layout, `read_only` (unless it has a default), `is_virtual` and hidden-without-reqd fields are excluded. `origin` comes from Plan 10 `fields.field_items`.
  - `inventories.template_csv(doctype) -> str` writes a header row of labels.
- **More functions and APIs:**
  - `inventories.draft_migration(map) -> int` creates entities from the cycle's templates with `template_json` filled.
  - APIs: `get_outputs` / `save_output`, `list_integrations` / `save_integration`, `list_migration` / `save_migration_entity`, `download_migration_template(doctype)`.
- **Stage B keys (business fields only):**
  - `outputs: [{output_type, ref_name, use, step_code, req_id}]`
  - `integrations: [{int_id, direction, system, trigger, payload, frequency, error_handling, owner_name, req_id, status}]`
  - `migration: [{entity, source_system, volume, cleansing_owner, cut_off, checks, method, req_id}]`
  - `template_json` is not included: it is AUTO and builder-side.

**Steps:**
- [ ] Write failing tests:
  - `test_output_inventory_standard_vs_configured`
  - `test_new_output_needs_requirement`
  - `test_integration_ids_never_reused`
  - `test_webhook_prefill_host_only`
  - `test_migration_template_from_meta`
  - `test_d2_migration_needs_requirement`
  - `test_schema5_stage_b_keys` (schema-4 packs re-hash unchanged)
- [ ] Implement → pass → verify unchanged.
- [ ] Commit `feat(intel): reports, integrations and data migration inventories`.

### Task 5: Schema 5 switch-over and UI

**Files:**
- Modify:
  - `signoff/snapshot.py` (`SNAPSHOT_SCHEMA = 5`)
  - `CycleDocument.vue` (§5, §9–11 render)
  - `DesignEditor.vue` (link "Catalog & inventories")
  - `RequirementRegister.vue` ("New output / integration / migration" create a requirement pre-filled with I1/I2/D2/C6/C7 needs)
  - `router.js`
  - `IntelHome.vue` (catalog version + "not curated" chips per cycle)
- Create:
  - `frontend/src/intel/pages/CatalogInventories.vue` (route `/intel/design/:map/inventories`, tabs Settings · Outputs · Integrations · Data migration)
  - `frontend/src/intel/components/{SettingsInventory.vue, OutputInventory.vue, IntegrationRegister.vue, MigrationPlan.vue}`
  - `frontend/src/intel/data/catalog.js` (+ `catalog.test.js`)

**Behaviour:**
- **Settings tab:** one row per item: business label, flow effect, current value, recommended value, client's choice, reason. A deviation is highlighted amber, and its reason is required inline.
- **Outputs tab:** grouped by type, with Standard/Configured chips.
- **Integrations tab:** a register form.
- **Migration tab:** entities with volume and owner. The template expands to its columns and has a CSV download.
- **Page root:** `h-full overflow-y-auto`.

**Steps:**
- [ ] Write vitest tests:
  - `flags deviation without reason`
  - `groups outputs by type`
  - `orders template columns mandatory first`
  - `shows not curated chip for other cycles`
- [ ] Implement → vitest + build → full Python suite (all stored packs re-hash).
- [ ] Take screenshots `p13-settings.png`, `p13-outputs.png`, `p13-migration.png`, `p13-client-view.png`.
- [ ] Commit `feat(intel): catalog and inventory pages, snapshot schema 5`.

### Task 6: Demo, re-sign, docs

**Files:**
- Create `flowlane/intel/demo/catalog_demo.py` (idempotent `setup(commit=True)` / `teardown()`).
- Modify `flowlane/intel/README.md` and roadmap §4.11 (design, as-built, rulings R88–R95).

**Demo content (Demo Trading Co, P2P and O2C):**
- **Setting choices:** drafted, then 3 deviations with reasons:
  - `po_required = Yes`: capex control;
  - `over_billing_allowance = 0`: strict 3-way match;
  - `so_required = No`: counter sales.
- **Outputs:** standard reports kept. The PO print format for capex is New, linked to the Plan 11 C6 requirement. One custom report, linked to the C7 requirement.
- **Integrations:**
  - `DTC-P2P-I01`: supplier portal (Both, nightly), linked to the I2 requirement;
  - `DTC-O2C-I01`: e-invoice portal via india_compliance (Outbound, on submit), linked to the M1 requirement;
  - `DTC-O2C-I02`: bank statement import (Inbound, daily, I1).
- **Migration entities:** volumes (Suppliers 420, Items 3,100, open POs 85; Customers 1,250, opening SIs 310), owners and cut-off `2027-03-31`.
- **Demo Retail Co:** setting choices only.
- **Re-sign Trading P2P and O2C:** stage A then B, schema 5, signatories as Plans 11 and 12. Verify stays unchanged (the A re-sign is a version bump with no cases; R78 effect as Plan 11).

**Steps:**
- [ ] Setup → verify unchanged (paste) → full suite → screenshots (client view showing §5 and §9–11 filled, other cycles' "not curated" chip).
- [ ] Commit `feat(intel): catalog demo for P2P and O2C`.
- [ ] Commit `docs(intel): OneBook standard catalog`.

**Rulings to record:**
- R88: catalog is seed JSON per ERPNext major, append-only, version hashed in A.
- R89: settings verified against meta at seed; missing ones skipped with a note.
- R90: current site values are never hashed; only the choice and reason are.
- R91: curation is descriptive only, so variant steps never change.
- R92: curated tests keep their drafted IDs; dropped ones are retired.
- R93: migration template is derived from meta; Data Import labels.
- R94: inventories are signed in B, business fields only.
- R95: depth before breadth; other cycles show "not curated".
