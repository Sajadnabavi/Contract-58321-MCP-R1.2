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
