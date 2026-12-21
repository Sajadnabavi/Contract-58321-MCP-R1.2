# Contract 58321 — AMD258 10X Hardening Audit

Date: 2026-12-21  
Base: R1.2 / build 58321-MCP-0.3.0  
Branch: amd258-10x-hardening-20261221  
Policy: additive / zero-deletion / free-only

## Confirmed defects corrected in this branch

1. **Football-Data response-time cutoff race.** The adapter previously stamped retrieval before the HTTP request. A slow request could complete after T−10 and still carry a pre-cutoff timestamp. Retrieval is now timestamped after the response body is received, and the completed response is rejected if it is post-cutoff.
2. **Undefined retrieval variable on Football-Data path.** AMD257's pipeline returned `retrieved_at_utc` but only initialized `retrieved` in the OpenLigaDB branch. It now derives the value from both completed provider-response timestamps and validates timezone awareness.
3. **Caller-supplied fixture kickoff not bound to the exact pairing.** Name-based execution previously accepted an arbitrary supplied kickoff after resolving team names. It now requires exactly one exact home-team/away-team/kickoff match in the same league-season snapshot and retains provider match ID, league and timezone metadata.
4. **Run1 / Run2-L evidence overlap was not surfaced.** Separate estimation and different seeds do not prove independent evidence. The pipeline now emits explicit overlapping match IDs and a dependency status.

## Known limitations deliberately not represented as fixed

- OpenLigaDB is a free community-maintained results/fixtures source; coverage and correctness still need corroboration.
- A six-hour scheduled fetch is not an exact T−10 capture. The AMD257 results pipeline does not create lineups, player minutes, injuries, xG, coach regime or tactical-event data.
- The AMD257 score-rate path is not the four-engine evidence-gated orchestrator. It must remain labelled results-only / estimated.
- The R5.43 four-engine gate validates declared metadata and typed payloads, but it does not yet cryptographically authenticate source publishers or prove each numeric model parameter was derived from the cited records.
- Run1/Run2-L sample overlap remains possible and is reported; it is not falsely relabelled independent.
- No chronological out-of-sample predictive improvement is claimed.
- No paid service, paid API plan, paid credits or paid hosting upgrade is introduced.

## Required acceptance tests

- Slow HTTP response crossing T−10 must be rejected using completion time.
- Name-based fixture execution must reject a kickoff that does not match the exact fixture.
- Name-based fixture execution must preserve the matched provider fixture ID.
- Existing regression suite must remain green.
- GitHub Actions must pass on this branch before merge.
- Render production deployment and real-fixture execution remain separate verification gates.

## Release boundary

AMD258 is a proposed hardening amendment until the branch tests pass and the changes are reviewed/merged. It does not supersede R5.43 or claim production activation.
