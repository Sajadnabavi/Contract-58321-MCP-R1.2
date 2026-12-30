# AMD328 — Mandatory No-Partial Forecast Execution and Anti-Bypass Lock

**Execution identity:** `58321-AMD328-MANDATORY-NO-PARTIAL-RELEASE-2026-12-31`

## Binding policy

This amendment is additive and inherits every prior Contract 58321 requirement. No forecast execution may start or be released through a legacy, results-only, caller-precomputed, manually supplied, or partial route.

A forecast is authorized only when the production route proves, in order:

1. Native Run1 acquisition from traceable raw evidence.
2. At least five eligible, distinct, newest-first records in each Run1 window.
3. Source ledger, raw-payload SHA-256, evidence-record lineage, fixture identity, and exact stadium-local T-10 verification.
4. Run1 analysis, feature/parameter construction, numerical engine consumption, Monte Carlo acknowledgement, and immutable freeze.
5. Complete Run1 postmortem covering all mandatory failure domains.
6. Only after the freeze and postmortem: fresh, independent Run2-L acquisition and rebuild, with at least five eligible home-only/away-only records in the two venue-specific windows.
7. Independent Run2-L features, parameter IDs, payload hash, random stream, engine consumption, and server acknowledgement.
8. All mandatory tactical and behavioral effects numerically consumed with source/evidence lineage.
9. A complete release gate. Run2-L Hard-Zero is selection-stage only and occurs after its full unmodified 1/X/2 vector is captured.

## No-partial rule

- Any failed or missing prerequisite aborts forecast execution/release. There is no PARTIAL forecast, provisional pick, degraded probability vector, silent fallback, padding, imputation, or synthetic evidence.
- Missing evidence may be collected or reported as UNKNOWN during preparation, but it cannot be converted into a forecast input.
- A failed run is an aborted run, not an incomplete forecast. No prediction result is returned.
- A route must not claim execution merely because a helper, diagnostic, model, or remote service was invoked.
- Real evidence must retain source URL/provider, retrieval and publication timestamps, raw payload hash, fixture/match identity, evidence record ID, method, uncertainty, numerical parameter, and actual engine consumer.
- Caller-supplied packages and probabilities are not proof of acquisition independence or execution order.

## Enforced changes in this amendment

- Dual-run orchestrator rejects any required window containing fewer than five verified matches.
- Exact stadium-local T-10 is a hard prerequisite; it no longer downgrades to a partial status.
- The orchestrator raises and returns no forecast payload unless all mandatory T-10, sample, behavioral, tactical, and numerical-consumption gates pass.
- MCP dispatch blocks the legacy AMD257 results-only routes, analyst-supplied package execution, and direct caller-supplied four-engine payload execution. These are bypass routes until connected to the single mandatory native sequential coordinator.
- Regression tests cover sub-five windows and missing T-10 rejection.

## Acceptance boundary

This amendment does **not** claim that a complete production sequential coordinator is already connected or that live fixtures have passed acceptance. Forecast routes remain locked until that coordinator is implemented, wired to the public MCP entry points, and passes route-level end-to-end tests, full CI, container build, and real-source acceptance. This explicit lock is intentional: it prevents the system from producing or presenting an incomplete forecast while implementation is unfinished.

## Non-negotiable invariants

`ADDITIVE / ZERO-DELETION / ZERO-SKIP / ZERO-FABRICATION / ZERO-SILENT-DEFAULT / ZERO-INVALID-INPUT / FULL-INHERITANCE / INDEPENDENT-RUNS / NUMERICAL-CONSUMPTION / EVIDENCE-LINEAGE / NATIVE-FIRST / NO-PARTIAL-FORECAST / FAIL-CLOSED`
