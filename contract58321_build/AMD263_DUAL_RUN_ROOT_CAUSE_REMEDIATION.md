# AMD263 — Dual-run root-cause remediation

Date: 2026-12-25
Base: amd258-10x-hardening-20261221
Policy: additive / zero-deletion / zero-skip / zero-fabrication / free-only

## Verified root causes

1. The public four-engine endpoint accepts caller-prebuilt Run1 and Run2-L engine configurations. It does not own the required acquisition -> analysis -> parameter construction -> server simulation order.
2. The recovery helper is callback-only and not wired to the public execution route.
3. The server exposes acquisition tools and a separate four-engine execution tool, but no single orchestrator proves that each output's evidence and derived features were independently rebuilt and that the server consumed each payload.
4. The prior PR's CI was not green: 2 tests failed in Open-Matchday. A same-day match was incorrectly included from a date-only feed; this also contaminated the xG mean (a future same-day 9.9 record entered a historical sample).
5. Raw multi-provider payload hashing and parameter/feature lineage need to be mandatory at the point where acquisition output is transformed and consumed.
6. Render production is attached to main, not this feature branch; deployment of this branch is not automatic because Render tracks main.

## AMD263 correction in this branch

- Add a strict state machine enforcing Run1 acquisition, five-match analysis, all-four-engine and Monte Carlo payload construction, server submission, server consumption proof, then Run1 freeze.
- Require a documented Run1 post-mortem before Run2-L acquisition.
- Require a fresh Run2-L acquisition ID, five home-team home matches and five away-team away matches, a new analysis ID, disjoint derived-feature IDs and parameter IDs, a different payload hash, and an independent Monte Carlo stream.
- Require the server to acknowledge completed execution and the exact payload SHA-256 it consumed, plus run ID, model version and output artifact.
- Record Run2-L's full 1/X/2 vector before Hard-Zero, then remove only frozen Run1's class.
- Require exact T-10, four named engine consumers, numerical parameter lineage and 90-minutes-plus-stoppage scope.
- Fix Open-Matchday date-only semantics by excluding the entire fixture date, because no time-of-day is available to establish pre-kickoff ordering.

## Important implementation boundary

The new state machine is an orchestration core with explicit provider, analysis, payload-builder and remote-server adapters. It does not fabricate missing providers or coefficients. The existing production MCP server still needs those concrete adapters wired into a new public fixture-level tool; until that wiring, real-data acquisition, server execution, CI and deployment are verified, no production full-runtime claim is permitted.

## Acceptance

- CI passes on this branch.
- Same-day Open-Matchday rows are excluded and blank xG stays UNKNOWN.
- Orchestrator order, post-mortem ordering, independent Run2-L rebuild, exact T-10, server payload consumption and Hard-Zero invariants pass tests.
- Concrete provider/feature adapters and a live server run prove both Run1 and Run2-L are consumed separately.
- Render production remains on main until reviewed/merged and deliberately deployed.
