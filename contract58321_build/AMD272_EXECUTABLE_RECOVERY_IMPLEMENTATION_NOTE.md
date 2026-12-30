# AMD272 executable recovery coordinator — implementation note

This change adds a small executable coordinator for AMD272's non-blocking recovery policy. It isolates the two acquisition calls and each module consumer, validates source/evidence identity, and records execution only when input IDs, method, output, and consumer identity are all present.

## Deliberate scope boundary

The coordinator is an executable library primitive and regression-tested independently. It does **not** by itself wire every existing provider, tactical engine, calibration registry, prediction route, MCP tool, or production service to the coordinator. Those integrations still require adapter-specific wiring and real fixture evidence. It does not claim calibrated 1/X/2 probabilities or authorize Double Chance release.

## Tests

Nine unit tests cover independent execution, provider outage isolation, consumer outage isolation, incomplete execution proof, acquisition-ID reuse, and evidence-ID overlap.

## Multi-source deep-recovery policy (>10X)

The phrase >10X is implemented as a depth-of-recovery policy, not as a promise that every field exists for every league. For each fixture, acquisition should fan out across independent provider families and alternate query routes, retain raw response hashes and timestamps, retry transient failures with bounded backoff, resolve aliases, reconcile fixture identity, and record field-level coverage. A website mirror or second endpoint backed by the same upstream payload is not an independent source.

### Source families already present in the repository's live-source CI probe

- OpenLigaDB — fixtures and full-time results.
- OpenFootball — open match/result feeds.
- StatsBomb Open Data — selected competitions, event and lineup JSON; limited competition coverage.
- Open-Matchday — daily CSV feeds including results, xG, shot and event fields where available; verify upstream usage terms.
- Football Charts — results, tables and goal timing; audit found same endpoint/payload hash in Run1 and Run2-L; reported terms restricted historical model training absent per-row publication timestamps.
- Football-data.org — competition/match feed; access is token/tier limited.
- API-Football — fixtures, lineups, player/team stats, injuries/sidelined and odds; free tier is request/coverage limited.
- ESPN public soccer feeds — scoreboards, team rosters and injury feeds; fixture/competition coverage must be verified.
- FotMob public endpoints — fixture and match detail surfaces; unofficial access surface, terms and stability must be checked.
- SofaScore public endpoints — scheduled events and match surfaces; bot controls and coverage can limit access.
- TheSportsDB — event/team/player metadata; free tier has method/limit restrictions.
- PitchAPI — optional token-based match, shots, lineup, event and advanced feeds; account entitlement applies.

These are candidate acquisition routes, not twelve guaranteed independent sources for every field. The CI probe is evidence of attempted access only; a field is usable only when the exact fixture, observation time, provider provenance, schema, and rights are verified.

### Required field-level provenance

For every value retain: value, unit, status (REAL / VERIFIED_DERIVED / EVIDENCE_BASED_ESTIMATE / UNKNOWN), source_id, source_key, retrieved_at_utc, event_or_match_id, payload_sha256, transformation method/version, and confidence/coverage metadata. Missing values remain UNKNOWN; they must never be silently zero-filled or averaged.

### Run1 / Run2-L independence

Run2-L must re-acquire home-only and away-only match evidence from the providers, after Run1 is frozen. The AMD272 coordinator now requires source payload hashes and rejects reuse of identical (source_key, payload_sha256) fingerprints across runs. Distinct HTTP requests that return identical bytes from the same endpoint do not pass the independence gate. Separate IDs alone are insufficient.

### Operational status

As of this implementation note, the repository contains multiple source probes and this PR adds a tested-intent coordinator, but this coordinator is not yet wired into every production prediction route. GitHub Actions for the current PR branch are queued; CI success is not yet established. The coordinator's source payload hash validation requires a canonical 64-character lowercase SHA-256 value. No claim is made that every league, every injury, every lineup, odds history, or every xG field is available from free public sources.

## Additional integration audit finding (2026-12-31)

Local reproduction found one regression in source fingerprint normalization: an uppercase URL scheme (`HTTPS://`) bypassed the HTTP(S) normalization branch. The coordinator now uses case-insensitive scheme detection. The nine AMD272 unit tests were rerun locally after that correction and pass.

The coordinator remains **not production-integrated**. A further sequencing issue must be resolved before acceptance: `execute_non_blocking_recovery` acquires both RUN1 and RUN2L packages in its initial acquisition loop, then runs consumers. It therefore does not itself enforce the required sequence of (1) Run1 acquisition and computation, (2) Run1 freeze/postmortem, and only then (3) fresh Run2-L acquisition. Do not wire this coordinator as the top-level orchestrator until it is refactored to enforce that order or delegated to the existing sequential orchestrator.

The production AMD257 path also currently obtains the four windows before the later rate construction and selection steps. It must not be described as satisfying the strict Run1-freeze-before-Run2-L requirement solely because it makes four separate provider requests.
