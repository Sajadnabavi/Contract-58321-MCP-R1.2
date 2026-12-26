# Contract 58321 — Full-System Engineering Audit
Date: 2026-12-26
Scope: repository, prediction engines, evidence adapters, MCP bridge, CI, Render service and forecast-release controls.
Policy: additive changes only; free-tier operation; no fabricated evidence; no claim of predictive improvement without chronological out-of-sample validation.

## Executive status

The repository is a working authenticated MCP bridge with several independent numerical components and a results-only AMD257 pipeline. It is not yet an accepted end-to-end production forecasting system. The latest audited Render deployment was live and health checks returned HTTP 200; GitHub CI run 321 passed its Python tests, compile step and Docker image build. Those checks establish software/build health, not forecast quality.

## Verified strengths

- Native score core computes full-space 1/X/2 probabilities with SciPy Skellam and adaptively expands exact-score support.
- Run1 draw preference is implemented as an inclusive <=3 percentage-point max-minus-min band.
- Run2-L retains a complete independent three-class vector before Hard-Zero and computes conditional probabilities over the two surviving classes.
- AMD263 orchestration validates sample lineage, independent acquisition/analysis/parameter identifiers, Monte Carlo seeds, server acknowledgements and payload hashes.
- Multi-provider adapters preserve missing fields as unavailable/UNKNOWN rather than silently converting them to zero.
- MCP endpoint requires Bearer authentication, uses constant-time comparison, limits request body size, and avoids returning stack traces/secrets.
- Render service is configured for automatic deploys from GitHub main and uses a health-check endpoint.

## Defects and production blockers confirmed by source inspection

### P0 — end-to-end path is not connected
The AMD263 dual-run orchestrator defines the strongest Run1 → freeze/post-mortem → independent Run2-L → server-consumption workflow, but the MCP server does not import/register that orchestrator or expose it as an MCP tool. The current public bridge exposes the four-engine typed-input route and the AMD257 results-only route. Therefore AMD263's end-to-end state machine is not currently callable through the deployed MCP interface.

### P0 — raw evidence is not yet a qualified numeric feature pipeline
The bridge validates evidence metadata, source links, evidence-record IDs and payload hashes. It does not independently prove that every supplied coefficient/lambda was derived from the underlying raw match observations by a validated transformation. This remains a hard gate before tactical/player/coach parameters can be treated as verified model inputs.

### P0 — exact T-10 capture and immutable event snapshot are absent
The health endpoint explicitly reports t_minus_10_capture: NOT_IMPLEMENTED; the on-demand multi-provider collector also reports no exact stadium-local T-10 snapshot. A retrieval timestamp or daily CSV snapshot is not a T-10 snapshot. Forecasts must label this limitation and must never consume information retrieved after the eligibility cutoff.

### P0 — no real-fixture four-engine acceptance
Synthetic and mocked tests do not demonstrate that the four engines consumed a real fixture's source-backed parameters. No verified real-fixture four-engine execution, raw-to-feature lineage acceptance, or production output artifact was found in the repository's current status records.

### P0 — predictive calibration is not established
The code can calculate retrospective Brier/Log Loss/reliability summaries, but there is no qualified chronological out-of-sample holdout demonstrating calibration or improvement. Engine fusion must remain disabled until a frozen baseline, time-ordered holdout, sufficient sample, confidence intervals and pre-registered acceptance thresholds exist.

### P1 — selection behavior had drifted between engines
Run2-L exact-survivor ties were resolved inconsistently: native, pathway, event-runtime and stateful branches did not all apply the same deterministic tie rule. The current update aligns those branches: when the two surviving classes are exactly tied and X is among them, X is selected; otherwise the maximum conditional probability is selected. This is a deterministic tie-break only, not a probability override. AMD257 and AMD263 already used the same exact-tie draw preference.

### P1 — live provider coverage is incomplete
- Render currently has API_FOOTBALL_KEY and the MCP bearer secret configured (names only checked; values were not read). No successful live API-Football field payload has been verified in this audit.
- PITCHAPI_API_KEY and FOOTBALL_DATA_TOKEN are absent from the Render service.
- OpenLigaDB supplies fixtures/results, not verified lineups, player minutes, injuries, xG or coach/tactical observations.
- Open-Matchday is a daily historical CSV source, excludes same-day rows conservatively, and is not suitable for live T-10 or current availability.
- StatsBomb Open Data is historical and limited to published competitions.
- API-Football free-tier request limits require bounded polling and caching.

### P1 — operational resilience and observability are incomplete
The deployed service is a single Free web instance. No persistent database/queue, durable acquisition store, retry ledger, replay mechanism, alerting, structured per-fixture audit store, or automated provider quota monitor is currently established. Render metrics returned sparse/empty CPU and HTTP latency series in this audit; health-check request logs were present. Historical build logs include repeated earlier requirements.txt path errors, but the latest deploy is live.

### P1 — source quality and model uncertainty
Provider coverage, identity resolution, timestamp semantics, source conflicts, duplicate feeds, opponent strength, venue context and missingness must be validated per field. Reposts of one upstream feed must not be counted as independent sources. Estimates require explicit method, sample, base evidence, uncertainty and validation; no effect coefficient should be promoted without chronological validation.

### P2 — model limitations
The native score core is an independent-Poisson baseline. The stateful/event branches are scenario simulators whose outputs are not jointly calibrated with the native/pathway branches. Their execution must not be presented as an ensemble consensus. Player, coach, tactical, set-piece, goalkeeper and score-state effects remain limited by available evidence and validated feature mappings.

## Changes applied in this audit

- Aligned exact Run2-L survivor tie-breaking across native, stateful, pathway and event-runtime modules.
- Added regression tests for exact-tie behavior in native, stateful and pathway modules.
- Added a guard against zero surviving probability mass in event-runtime Hard-Zero.
- Changes are committed to GitHub main and trigger CI/Render auto-deploy. Final acceptance is pending the resulting CI and live deployment checks.

## Required remediation sequence

1. Wire AMD263 into the MCP/production entry point only after concrete acquisition, analysis, payload-builder and server-simulation adapters exist; expose a capability status that clearly distinguishes implemented, callable, executed and verified.
2. Build a deterministic raw-evidence-to-feature layer with schema/versioned transformations, units, identity joins, duplicate/dependency controls, source conflict resolution, missingness and per-parameter lineage.
3. Implement exact stadium-local T-10 capture, source retrieval cutoff enforcement, immutable raw payload retention and reproducible snapshot IDs. If T-10 is unavailable, permit only a clearly labelled PARTIAL/UNKNOWN forecast from eligible pre-cutoff evidence; never mislabel it as T-10.
4. Execute both runs against real fixtures, preserving independent evidence recovery and parameter construction, and prove server-side consumption by payload hash.
5. Establish chronological calibration: frozen model and baseline, pre-registered thresholds, sufficient sample, Brier/Log Loss, reliability, draw-specific metrics, confidence intervals and subgroup reporting.
6. Add quota-aware caching, bounded retries/backoff, idempotency, persistent audit storage, health/readiness separation, structured logs and alerts within the free-tier constraint.
7. Only then enable any cross-engine fusion or claim forecast improvement.

## Release decision

Current release classification: BASE MCP SERVICE LIVE; RESULTS-ONLY ESTIMATES AVAILABLE; FULL FOUR-ENGINE REAL-MATCH FORECAST NOT ACCEPTED.

No code test, successful health check, or deployment status alone is evidence of improved match-prediction accuracy.

## Follow-up correction — CI failure diagnosis (2026-12-27)

The failed CI run 52004148520 was inspected at job-log level. The container-build job passed and 160 tests passed; one native Run2-L tie test failed because its second fixture did not actually encode a tie: it supplied P(1)=0.20, P(X)=0.40, P(2)=0.40, then removed X, leaving P(2)>P(1). The expected value "1" was therefore inconsistent with the test input. The test was corrected to use a separate vector P(1)=0.40, P(X)=0.20, P(2)=0.40 for the Run1=X case. The production selector was not changed because its stable class order correctly selects "1" when the two non-draw survivors are tied.

This test correction is committed separately. It is not evidence that the broader production blockers above have been resolved. CI and Render acceptance for the correction must be checked independently.

## Non-negotiable execution policy clarification

A missing provider field, missing optional source, or absent exact T-10 snapshot must not automatically prevent the system from executing every other defensible computation. The system must:
- retrieve and analyze the mandatory five-match samples itself for Run1 and independently for Run2-L;
- derive numeric results-only features from actual match records where available;
- build only evidence-backed estimates for unavailable fields, with source match IDs, transformation, sample size and uncertainty;
- execute every engine branch whose required inputs can be validly constructed, while recording unsupported sub-branches as PARTIAL/UNKNOWN;
- preserve a results-only/partial forecast route when exact T-10 or advanced player/tactical fields are absent, without relabelling that output as a complete four-engine/T-10 execution;
- report a hard stop only when the minimum inputs for the specific calculation itself cannot be recovered or defensibly estimated.

The current implementation still does not satisfy this end-to-end policy for all four engines. In particular, AMD263 is not registered in the MCP bridge and raw-match-to-four-engine feature construction is not qualified. Those are implementation tasks, not acceptable reasons to abandon the five-match results-only analysis.

## Follow-up code changes committed — 2026-12-27

- Corrected the native exact-tie regression test: its former second probability vector was not a tie after Run1= X was removed. Production tie selection was retained; the test now supplies an actual 1/2 tie.
- Changed AMD257's normal execution path to use a labelled pre-kickoff PARTIAL results-only forecast by default when exact T-10 is unavailable. Strict T-10-only behavior is now an explicit opt-in via `--strict-t10` / `allow_partial_non_t10=False`. Post-kickoff captures remain rejected; five-match sample gates remain mandatory.
- Updated the MCP tool descriptions to accurately state that eligible pre-kickoff AMD257 execution is partial by default.
- Changed the AMD263 orchestrator's T-10 handling so missing or mistimed T-10 snapshots downgrade the result to `DUAL_RUN_SERVER_EXECUTION_PARTIAL_T10_UNAVAILABLE` instead of aborting otherwise valid Run1 and Run2-L execution. Per-run T-10 qualification is included in the output. Source records after kickoff, insufficient samples, invalid provenance, and failed server-consumption acknowledgements remain hard failures.
- Added regression coverage for missing and mistimed T-10 snapshots continuing through both simulations.

**Acceptance status:** these changes are committed, but the latest CI run and Render deployment are still queued/in progress at the time of this update. The AMD263 orchestrator is still not wired into the deployed MCP tool registry; raw-match-to-four-engine feature construction, real-fixture four-engine acceptance, exact T-10 capture, and chronological calibration remain unresolved. Do not treat this amendment as full production acceptance.


## Critical T-10 false-positive correction — 2026-12-27

A source-level audit found a false-positive path in AMD257: OpenLigaDB's completed HTTP response timestamp was accepted as an exact T-10 capture when it happened to fall within ±2 seconds of kickoff minus ten minutes. The OpenLigaDB adapter explicitly states that this timestamp is not an immutable stadium-local T-10 snapshot. This could incorrectly upgrade a results-only output's T-10 label.

Correction committed:
- OpenLigaDB response timestamps can no longer qualify as T-10, even if they coincide with the cutoff.
- Only an eligible pre-kickoff response can feed the partial results-only path.
- Strict T-10 mode correctly rejects this provider path because it cannot prove the required snapshot.
- AMD257 output is always labelled PARTIAL_RESULTS_ONLY for OpenLigaDB; the broader four-engine release gate remains blocked.
- Regression tests cover the exact-coincidence false-positive and explicit partial status.

This correction removes a false claim; it does not implement T-10 capture or complete the AMD263 production path.

## Additional root-integrity fixes — 2026-12-27

The follow-up source audit identified and corrected three more acceptance defects:

1. **Provider cutoff race:** football-data.org retrieval time was recorded before the HTTP request. A request begun before T-10 could complete after T-10 and still pass. The adapter now records completion time after reading the full response and rejects any response completed after the T-10 cutoff. Regression tests cover both rejection and correct completion-time provenance.
2. **AMD263 sample eligibility:** source retrieval was checked only against kickoff, and match samples were not required to be newest-first or pre-T-10. AMD263 now rejects source retrieval after T-10, rejects samples at/after the cutoff, requires W/D/L final results, validates all sample IDs, and requires newest-first order for the five-match evidence windows.
3. **Public engine bypass:** payload hashes and source links were enforced in the MCP wrapper but not at the public execute_integrated_engines function boundary. The engine entry point now independently checks all four engine payload hashes against the manifest, verifies per-run evidence-record IDs are assigned to the named consumer, and resolves pathway/event/stateful source references against the source ledger. The direct engine evidence gate now also requires both Run1 all-venue five-match samples in addition to Run2-L's venue-specific samples.

These changes harden evidence eligibility and input integrity. They do not create missing provider data, implement an exact T-10 capture service, connect AMD263 to the deployed MCP execution route, or establish chronological predictive calibration.

The latest CI and Render deployment for the combined changes must pass before this revision is accepted. A passing build is software-integrity evidence only, not forecast-quality evidence.