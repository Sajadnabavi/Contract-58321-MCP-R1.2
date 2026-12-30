# AMD337 — Single-Run Native Evidence Acquisition Adapter

**Execution identity:** `58321-AMD337-SEQUENTIAL-NATIVE-ACQUISITION-2026-12-31`

## Purpose

Add a provider acquisition boundary that can retrieve exactly one run's required windows per invocation. This removes the four-window prefetch behavior from any future sequential coordinator adapter.

## Enforced behavior

- `RUN1` invocation fetches only the all-venue home-team and all-venue away-team windows.
- `RUN2L` invocation fetches only the home-only home-team and away-only away-team windows.
- No call to this adapter fetches both runs.
- API-Football is queried per run; each endpoint response retains raw payload SHA-256, retrieval timestamps, match identity, source IDs, evidence IDs, and missing-detail status.
- OpenLigaDB fallback is invoked only for the same requested run and its snapshot/cache status is preserved.
- The adapter returns explicit sample counts and never pads, blends duplicate match identities, or fabricates absent event/player/lineup fields.
- It is an acquisition adapter only. It does not claim exact T-10 capture, four-engine execution, calibration, or forecast-release eligibility.

## Required coordinator sequence

The production coordinator must call RUN1, complete all Run1 consumers, immutable freeze, and full postmortem, and only then call RUN2L. This adapter does not independently authenticate the caller's lifecycle barrier; production route wiring and event-ledger assertions remain required acceptance work.

## Acceptance boundary

AMD337 tests prove each invocation fetches only its own two windows. They do not prove the MCP production prediction routes are wired to the adapter, nor that all four calibrated engines are released. AMD328's forecast lock remains in force until the full native coordinator, exact T-10 capture, calibrated feature consumers, route-level end-to-end tests, full CI, container build, and real-source acceptance all pass.

## Invariants

`ADDITIVE / ZERO-DELETION / ZERO-SKIP / ZERO-FABRICATION / ZERO-SILENT-DEFAULT / FULL-INHERITANCE / RUN1-RUN2L-SEPARATION / NATIVE-FIRST / NO-PARTIAL-FORECAST / FAIL-CLOSED`
