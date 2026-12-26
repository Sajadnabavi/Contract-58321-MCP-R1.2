# AMD266 — Render Failure Isolation & Native Continuation

Status: **CONTRACT REGISTERED — IMPLEMENTATION/OUTAGE ACCEPTANCE NOT YET VERIFIED**
Canonical prediction root remains R5.43 / AMD194–AMD255. This is an additive requirement; it does not delete or supersede prior modules.

## 1. Non-critical Render dependency

Render is an auxiliary/parallel execution and hosting path, never a critical dependency for the Contract 58321 prediction pipeline. DNS, network, TLS, authentication, service availability, timeout, deployment, or HTTP errors affecting Render MUST NOT stop independent native computation or other independent acquisition routes.

## 2. Required continuation behavior

When Render is unavailable, the orchestrator MUST:
- record the Render failure with route, attempt, timestamp, error class, and bounded retry outcome;
- immediately continue all locally available and independently executable evidence acquisition and validation;
- continue previous-match analysis, player/lineup/availability/tactical/behavioral analysis when evidence is available;
- execute native score and pathway calculations when their typed, provenance-validated inputs are available;
- execute Run1 and freeze its selected class only after its own required analysis and validation;
- start the independent Run2-L evidence/recovery chain and execute it only when its own evidence and input gates pass;
- continue score-distribution QC, Hard-Zero, Draw Guard, and Double Chance only when their prerequisites are satisfied;
- produce a truthful partial or completed report instead of failing the entire prediction solely because Render failed.

A stage may be blocked only by that stage's own missing/invalid dependency, never merely by Render unavailability.

## 3. Bounded non-blocking Render retries

Render retries MUST be bounded and non-blocking. They MUST NOT hold locks, block worker threads, delay native execution, or make native execution wait for a remote response. Retry policy must define maximum attempts, timeout, backoff, and terminal state. No infinite retry loop.

## 4. Honest status and provenance

Report Render and native execution independently. Allowed examples:
- RENDER: AVAILABLE / UNAVAILABLE / TIMEOUT / AUTH_ERROR / SERVICE_ERROR
- NATIVE_EXECUTION: CONTINUED / COMPLETED / PARTIAL / BLOCKED_BY_OWN_INPUT
- RUN1: EXECUTED / PARTIAL / BLOCKED_BY_OWN_INPUT
- RUN2L: EXECUTED / PARTIAL / BLOCKED_BY_OWN_INPUT

Never claim Render accepted, consumed, or returned a payload unless the actual request/response and consumer trace prove it. A health check, HTTP 200, upload, hash, or successful deployment alone does not prove numerical consumption. Never manufacture a prediction or probability to conceal an unavailable dependency.

## 5. Acceptance tests (mandatory before marking AMD266 implemented)

1. Simulate Render DNS/connect failure.
2. Simulate Render connect/read timeout.
3. Simulate Render authentication failure.
4. Simulate Render 5xx/service failure.
5. Verify native execution starts/continues without waiting for retries.
6. Verify Run1 and Run2-L maintain separate evidence packages, acquisition identifiers, input bindings, and execution traces.
7. Verify a Render failure does not alter native numerical outputs for identical inputs.
8. Verify only a stage with its own invalid/missing inputs is blocked.
9. Verify bounded retries terminate and are recorded.
10. Verify the final report clearly distinguishes Render state, native state, Run1 state, Run2-L state, and overall prediction status.

## 6. Current repository inspection note

At registration time, `contract58321_build/contract58321_engine.py` exposes a local `execute_integrated_engines` path that calls the four numerical branches directly and contains no Render request. The repository README states that no Render deployment/connection is configured or verified. This is evidence that this local function is not directly coupled to Render; it is NOT evidence of a live outage test, a deployed failover controller, or a completed real-match forecast.

## 7. Release rule

AMD266 remains **REGISTERED / NOT IMPLEMENTATION-ACCEPTED** until the failover controller is integrated into the actual execution entry point(s), the tests above pass in CI, and a trace demonstrates native continuation during a real or controlled Render outage. Preserve all prior Contract 58321 requirements, including independent Run1/Run2-L, evidence provenance, no fabricated defaults, and 90 minutes plus stoppage time only (no extra time or penalties).

**Final rule: Render may assist; Render failure must not stop independently executable Contract 58321 work.**


## 8. Additive implementation update — native-first issue queue

The repository now includes `.github/workflows/contract58321-issue-queue.yml`. It accepts a fixture JSON request through an issue opened with title prefix `[58321]`, then executes the native AMD257 OpenLigaDB results-only Run1 / independent Run2-L baseline without Render, an MCP bearer secret, or Football-Data credentials. The existing `.github/workflows/contract58321-render-handoff.yml` has been rewritten so native execution is attempted before Render and the Render call is optional/non-blocking. Static regression checks are in `test_amd266_native_first.py`.

This implements a **Render-independent native baseline route** in GitHub Actions. It does not yet implement the full AMD263 four-engine analyst-package pipeline locally, and it does not prove a controlled outage trace for a live Render request. The no-secret queue remains results-only and must preserve UNKNOWN for absent player/tactical/event evidence. A genuine full-contract result cannot be guaranteed when the fixture cannot be resolved or required evidence is absent.
