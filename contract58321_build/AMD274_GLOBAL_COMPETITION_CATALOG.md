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
- `football_charts_competition_dataset.py` imports the exact country/league pairs available in the Football Charts CC BY 4.0 historical dataset into competition-scoped season files, retaining source-file and row hashes, attribution, scores, UTC kickoffs, and goal minutes only where present. It does not invent scorer-side attribution.
- `openfootball_global_dataset.py` discovers and imports public-domain `openfootball/football.json` files for requested lower divisions and selected global competitions, including England League One/Two, Italy Serie B, Spain Segunda, France Ligue 2, Argentina, Brazil A/B, Colombia, Mexico, MLS, Egypt, Algeria, Morocco, UEFA Champions League, CONMEBOL Libertadores, and the Austrian/German domestic cup datasets published in the repository. It retains date-only limitations and source hashes.
- `openfootball_world_competitions.py` extends public-domain coverage through `openfootball/world`: Cameroon, Nigeria (including second tier), South Africa, Costa Rica, Saudi Arabia, Mexico (including Liga de Expansión), African club competitions, and CONCACAF Champions Cup. Its text parser retains scorer-minute/side events only when they reconcile with the full-time score. It uses season-level precedence to avoid duplicating CC BY, API and `football.json` data.
- OpenFootball season imports defer to CC BY/API evidence for the same competition-season where an acquisition is already recorded, preventing avoidable cross-provider double counting. The chronological loader now reads nested competition-season files and reconciles same-day cross-source records conservatively; ambiguous multiple exact kickoffs are kept separate and date-only rows are not guessed onto them.
- `historical_evidence_merge.py` enforces additive-only snapshot refreshes: previously observed match rows are retained, finished scores cannot be erased by later incomplete rows, score revisions retain provenance, and source-season reports merge rather than shrink.
- The acquisition workflow stages only files that exist (not directory deletions), rejects staged deletions, and retries branch pushes after concurrent updates. Prior AMD274 diagnostics are archived under a versioned history folder before the latest coverage matrix is written.
- `run_amd274_global_training.py` runs separate historical diagnostics for the requested league competition IDs and emits a per-competition coverage matrix: exact source seasons, Run1/Run2-L pair state, live-fixture identity, stadium timezone/T−10 and draw-pathway calibration. Missing source evidence stays explicit; it never promotes a cup family into a league model or authorizes public predictions.
- `.gitignore` prevents personal API acquisition outputs from being committed as public raw/derived provider data; CC BY and public-domain normalized datasets are retained with source attribution.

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
- A separate Football Charts open dataset is CC BY 4.0 and includes a fixed 2023–2026 snapshot. Its coverage is mapped per competition and season; it is not evidence that every requested lower division or cup is covered.
- OpenFootball `football.json` is public-domain match data. It supplies competition-season results for selected lower divisions and global leagues/cups, but kickoff is day-only and there are no goal-event minutes or scorer-side events. It cannot satisfy T−10 or behavioral draw-pathway gates by itself.
- OpenFootball `world` text data is also public domain. It can contain scorer-minute events, but only reconciled events are retained; match dates/local times do not establish verified stadium timezone or T−10 eligibility.
- The API acquisition workflow uses at most 25 no-key requests/day (one catalogue request plus up to 24 season-result requests), records only diagnostic metadata for that personal-use API, and does not commit its result payloads.

## 4. Remaining acceptance work

For each named competition and each discovered cup edition:
1. Identify an authorized, accessible source and document its terms, attribution, endpoint, quota, and historical depth.
2. Acquire actual season-level fixtures/results and retain source URLs, retrieval timestamps, raw payload hashes, and provider-native IDs.
3. Resolve stable team and fixture identities without fuzzy score-based joins; quarantine conflicting records.
4. Measure season completeness and recent-five-match eligibility separately for Run1 (all venues) and Run2-L (home-only home team; away-only away team); the new historical imports are evidence inputs, not yet proof that every team has five eligible matches.
5. Prove independent Run1 and Run2-L acquisition, feature, parameter, and execution lineage.
6. Run competition-specific schema, chronology, duplicate, score reconciliation, source outage, and model-validation tests.
7. Validate score-state/draw pathways and the full score-space; missing event/lineup/tactical evidence remains UNKNOWN.
8. Require chronological untouched holdouts and the applicable minimum sample gates before any promotion.

## 5. Explicit non-claims

AMD274 does not claim that all registered competitions have a live adapter, historical results, five eligible matches, independent dual-run execution, calibration, or release authorization. No fabricated provider coverage or season counts are permitted. An entry advances from UNKNOWN only after an evidence-backed verification artifact is committed.

**Status:** CANONICAL CATALOG, THREE FREE-SOURCE ACQUISITION PATHS (CC BY 4.0, OPENFOOTBALL JSON/TXT, AND BOUNDED PERSONAL-USE API), NESTED HISTORICAL TRAINING INTEGRATION AND REGRESSION TESTS IMPLEMENTED; ACQUISITION/TRAINING WORKFLOW IS IN PROGRESS; PER-COMPETITION IDENTITY RECONCILIATION, LIVE FIXTURE/T−10, PAIRED RUN1/RUN2-L HOLDOUT CALIBRATION AND RELEASE REMAIN UNACCEPTED.
