# AMD290 — Connection-Independent Resilience

**Contract:** additive to R5.43 and every inherited AMD amendment. Zero-deletion, zero-skip, zero-fabrication, zero-silent-default, full-inheritance, independent-runs, evidence-lineage integrity, no-global-stop.

## Production integration

AMD290 is wired into `contract58321_build/contract58321_amd257_pipeline.py`, not only provided as a standalone utility.

- OpenLigaDB: independently attempts four captures (Run1 home, Run1 away, Run2-L home, Run2-L away). Each route has its own status record. If a fresh request fails, a previously acquired snapshot is accepted only after independent provenance/timezone/T-10 revalidation and is labelled `VERIFIED_CACHED_REUSE_NOT_INDEPENDENT_LIVE_CAPTURE`; it is never misreported as a fresh independent capture.
- football-data.org: independently attempts all four team/run acquisitions with bounded retries. One route's exception does not cancel the remaining route attempts. A missing required window remains UNKNOWN and produces an unresolved artifact, not a guessed rate or pick.
- Initial OpenLigaDB failure: attempts the six-season historical/cache route. If no eligible pre-cutoff snapshot exists, returns a structured unresolved artifact instead of raising a misleading forecast result.
- Name-based fixture resolution: attempts direct current-season data, then historical/cache resolution. Historical team-name resolution does not establish fixture identity; the exact pairing and kickoff must still be verified before analysis.
- Post-cutoff and timezone-naive captures are rejected. Historical reconstruction remains the final fallback after normal acquisition and only consumes completed real match records.
- If any required five-match window remains empty after reconstruction, numerical rate/Monte Carlo/pick generation is blocked and the unresolved artifact explains why.

## Isolation and release policy

1. Run1 and Run2-L are separately acquired and separately filtered; no Run1 probability, derived coefficient, or reconstruction context is passed to Run2-L.
2. Shared immutable source data can be used only as a degraded, explicitly labelled and independently revalidated fallback. It does not satisfy the claim of independent live capture.
3. Acquisition errors are recorded with run ID, team ID, route, attempt, exception class and reason.
4. Unknown is never converted to zero, league average, fabricated match row, or silent default.
5. The resilience layer does not bypass the four-engine evidence bindings, chronological calibration, draw pathway, strength/context reconciliation, T-10, or Double Chance release gates.
6. Render and GitHub Actions remain auxiliary to native execution.

## Tests

- `test_contract58321_resilience.py`: independent run primitive, estimate contract, route and estimator isolation.
- `test_contract58321_amd290_integration.py`: native pipeline adapter integration, live-vs-cache classification, post-cutoff cache rejection, isolated provider retries, and fail-closed unresolved artifact.

## Acceptance boundary

Code-level integration and focused tests are present in this PR. End-to-end acceptance still requires CI success on the final head, failure-injection through the complete CLI path, and fixture-level evidence demonstrating that all four windows are sourced and consumed independently. A passing adapter test is not a real-match validation and does not authorize full Contract 58321 prediction release.
