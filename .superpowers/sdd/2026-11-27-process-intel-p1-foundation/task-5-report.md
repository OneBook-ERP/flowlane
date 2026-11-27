# Task 5 report: P2P variants

Commit f69e6d0 `feat(intel): P2P variant catalogue`.

TDD: RED = after creating DocTypes/tests and migrating, test_variants gave failures=2, errors=2 (0 != 13 variants, no seed/resolver). GREEN = after seed + resolver, test_variants 4/4 OK; catalog.test_seed 3/3, extract.test_runner 8/8, intel.test_setup OK.

Files: DocTypes intel_variant (autoname `{cycle}-{variant_name}`, uniqueness validated in controller) and intel_variant_step; flowlane/intel/catalog/variants.py (resolve_variant_steps, variant_available, find_transition); seed/variants_p2p.json (13 variants); seed.py (_load_variants runs run_extraction() if no Done run); test_variants.py.

Availability on intel.localhost (checked after ensure_catalog, rolled back): all 13 variants available = True, including RFQ-led (MR->RFQ and RFQ->SQ Mapper pairs exist, so no Dashboard fallback).

Concerns: resolver matches by from/to/kind for ALL kinds (not fingerprint), since several mapper methods / link specs can produce the same edge; step.transition stored at seed time is a convenience link (prefers active), availability is computed live. Variants seeded with short names (e.g. "Skip receipt"); description holds the longer text. Variant rows are not seeded if the runner fails (exception propagates).

## Fix round 1
- run_extraction failure in _load_variants now logged (frappe.log_error) and variants skipped (returns 0); test added.
- resolve_variant_steps/variant_available take optional cycle.
- RFQ-led added to availability test.
All four suites pass (6/3/8/3 tests).
