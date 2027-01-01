# AMD386 — native acquisition wiring for AMD384/AMD385

## Purpose
Invoke the AMD384 independent goal-sequence comparator and AMD385 cross-provider fixture resolver from the OpenLigaDB historical evidence acquisition path. This makes the feature part of the evidence-acquisition call rather than a detached utility.

## Runtime path
For every selected historical OpenLigaDB match in a RUN1 or RUN2-L OpenLigaDB acquisition:
1. Preserve the raw OpenLigaDB match record and its enclosing snapshot retrieval timestamp/hash.
2. Normalize and validate the primary goal sequence against the recorded full-time score.
3. If `API_FOOTBALL_KEY` is configured, resolve exactly one API-Football fixture using UTC kickoff, exact normalized home/away names, finished status and final score.
4. Only after unique identity resolution, fetch the second goal-event feed and invoke AMD384's independent comparator.
5. Record the fixture lookup and API-Football event payload hashes, source IDs, provider origins and retrieval timestamps in the source ledger.
6. Mark the goal-sequence recovery as `REAL_VALID_CROSSCHECKED` only when both independent goal sequences agree. A conflict, ambiguous fixture, provider failure, missing credential or missing retrieval timestamp remains fail-closed.
7. Keep `events_complete=false`: this verifies goals only. Cards, substitutions, shots and every other unacquired event class remain UNKNOWN.

## ChatGPT execution contract
The callable path is `acquire_professional_evidence_run(...)` / `acquire_professional_evidence(...)`, through `_openligadb_run` whenever an OpenLigaDB window is acquired. The cross-check uses an injected/owned HTTP client within the Python runtime; it does not depend on Render or a deployed service.

The API-Football key is read from `API_FOOTBALL_KEY` and must be provided through a secure runtime secret/environment configuration. It is never printed or included in result payloads. If this environment variable is absent, the acquisition still proceeds using available OpenLigaDB results, but the independent cross-check explicitly reports `NOT_RUN_API_FOOTBALL_CREDENTIAL_UNAVAILABLE` and does not authorize release.

## Boundaries
- This wiring currently runs for OpenLigaDB-selected historical windows; it does not yet cross-check every API-Football-selected window when API-Football alone satisfies all sample targets.
- It does not convert goal-only agreement into a complete match timeline.
- It does not establish four-engine numeric consumption, calibration, or final forecast release.
- CI tests use mocked provider responses. A live provider cross-check remains a separate evidence event and must be captured per match.
- No missing source, event class or credential is silently defaulted.
