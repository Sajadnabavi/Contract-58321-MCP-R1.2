# AMD274 — Global Competition Catalog Expansion

**Authority:** Additive to Contract 58321 R5.43 and all prior amendments.  
**Policy:** ADDITIVE / ZERO-DELETION / ZERO-SKIP / ZERO-FABRICATION / ZERO-SILENT-DEFAULT / FULL-INHERITANCE / INDEPENDENT-RUNS / EVIDENCE-LINEAGE-INTEGRITY.  
**Scope:** All competitions explicitly requested in the user's 2026-12-28 expansion list, including lower divisions, national teams, continental club competitions, youth/reserve competitions, and domestic cup discovery families.

## 1. Implementation delivered in this amendment

- `contract58321_build/contract58321_competition_catalog.py` provides a machine-readable registry with stable competition IDs, canonical names, countries/regions, competition types, tiers, age groups, and aliases.
- Duplicate labels in the request are normalized to one stable entry without dropping the underlying scope.
- Domestic cup discovery families are registered for every country represented by a requested domestic league. A family is a discovery scope, not an assertion that a particular cup edition or source has already been acquired.
- UEFA and FIFA national-team scopes are distinct.
- UEFA Champions League, Europa League, Conference League, CONMEBOL Libertadores/Sudamericana, CONCACAF Champions Cup, Central American Cup, Caribbean Cup, and a discovery umbrella for other Latin American club competitions are registered.
- `test_contract58321_competition_catalog.py` tests ID uniqueness, requested coverage, all-55-UEFA domestic-cup discovery scope, additional cup-country scope, duplicate-label normalization, fail-closed defaults, export status, and unknown-ID handling.
- `build_multi_region_registry.py` derives the provider-discovery registry from the canonical catalog, preventing the older hand-maintained source list from silently substituting English Championship for English League Two or omitting newly added scopes.
- `multi_region_competition_sources.py` performs exact competition-name plus country discovery, preserves provider season strings, enforces persistent daily request budgets, retries failed seasons, and keeps ambiguous/no-match scopes unresolved.
- The normalizer retains provider match IDs, explicit UTC kickoff only, half-time/full-time scores, first-goal/minute fields when actually supplied, source URL and attribution. Name-derived team keys are explicitly non-canonical; no stadium-local T−10 eligibility is inferred.
- Source-acquisition regression tests cover cross-country false matches, ambiguity, invalid scores, missing UTC, provider season formats, quota accounting, retry behavior, and identity/attribution limits.
- `.gitignore` prevents personal API acquisition outputs from being committed as public raw/derived provider data.

## 2. Evidence and release semantics

Every entry is initialized with:
- source status: `UNKNOWN`
- historical seasons: `UNKNOWN`
- team identity: `UNKNOWN`
- fixture identity: `UNKNOWN`
- Run1: `NOT_VALIDATED`
- Run2-L: `NOT_VALIDATED`

This is intentional. Catalog registration is not evidence acquisition, adapter implementation, team/match identity resolution, or model validation. The registry does not authorize a prediction or a competition to be described as operationally supported.

## 3. Source constraints verified for the free Football Charts API

- Official API documentation exposes 100 league entries and season-specific results. The no-key REST allowance is 25 requests/day per IP; a free key is 100/day before email confirmation and 200/day after confirmation. The free tier covers the current and previous season only; older seasons require a paid Personal plan.
- Free API use is personal-project use with attribution; raw data redistribution is not permitted. API-derived acquisition outputs are therefore excluded from repository commits. This route is not treated as a historical multi-year archive.
- The results endpoint supplies full-time/half-time scores, UTC kickoff and first-goal minute. Complete goal-minute arrays are paid-plan fields, and player/lineup data is not supplied. The free API therefore cannot by itself satisfy full draw-state behavioral evidence.
- A separate Football Charts open dataset is CC BY 4.0 and includes a fixed 2023–2026 snapshot. Its coverage is a separate source and must be mapped per competition; it is not evidence that every requested lower division or cup is covered.

## 4. Remaining acceptance work

For each named competition and each discovered cup edition:
1. Identify an authorized, accessible source and document its terms, attribution, endpoint, quota, and historical depth.
2. Acquire actual season-level fixtures/results and retain source URLs, retrieval timestamps, raw payload hashes, and provider-native IDs.
3. Resolve stable team and fixture identities without fuzzy score-based joins; quarantine conflicting records.
4. Measure season completeness and recent-five-match eligibility separately for Run1 (all venues) and Run2-L (home-only home team; away-only away team).
5. Prove independent Run1 and Run2-L acquisition, feature, parameter, and execution lineage.
6. Run competition-specific schema, chronology, duplicate, score reconciliation, source outage, and model-validation tests.
7. Validate score-state/draw pathways and the full score-space; missing event/lineup/tactical evidence remains UNKNOWN.
8. Require chronological untouched holdouts and the applicable minimum sample gates before any promotion.

## 5. Explicit non-claims

AMD274 does not claim that all registered competitions have a live adapter, historical results, five eligible matches, independent dual-run execution, calibration, or release authorization. No fabricated provider coverage or season counts are permitted. An entry advances from UNKNOWN only after an evidence-backed verification artifact is committed.

**Status:** CANONICAL CATALOG AND PROVIDER-DISCOVERY ADAPTER IMPLEMENTED; REGRESSION TESTS ADDED; LATEST CI VALIDATION PENDING; ACTUAL PER-COMPETITION ACQUISITION, IDENTITY RECONCILIATION, PAIRED RUN1/RUN2-L, HOLDOUT CALIBRATION AND RELEASE REMAIN UNACCEPTED.
