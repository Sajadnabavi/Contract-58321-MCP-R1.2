# CONTRACT 58321 — AMD258 NATIVE EXECUTION AMENDMENT
## 10X HARDENING: TEMPORAL INTEGRITY, FIXTURE IDENTITY, DEPENDENCY AUDIT
Date: 2026-12-21
Base: R5.43 / AMD194–AMD257 and MCP R1.2 / build 58321-MCP-0.3.0
Branch: amd258-10x-hardening-20261221
Policy: ADDITIVE / ZERO-DELETION / ZERO-SKIP / ZERO-FABRICATION / FREE-ONLY

This amendment is additive. It does not silently replace R5.43, AMD255, AMD257 or the four-engine evidence gate. It becomes canonical only after review, merge, production verification and Library registration.

## 1. Provider retrieval-time integrity

1.1. A provider retrieval timestamp MUST be captured after the complete response body is received, not before request dispatch.
1.2. T−10 eligibility MUST be checked against the completed retrieval timestamp.
1.3. Any response completed after the exact fixture T−10 cutoff is ineligible for that fixture's pre-match evidence.
1.4. Every provider call in a multi-provider acquisition must be checked independently; the latest completed retrieval time must be retained in the aggregate audit.
1.5. A provider response timestamp is not an exact T−10 snapshot unless its capture time independently matches the required cutoff and the snapshot identity is retained.
1.6. No earlier pre-request timestamp may be used to relabel a later response as eligible.

## 2. Fixture identity binding

2.1. Name resolution alone is not fixture identity.
2.2. If a caller supplies kickoff, the exact home-team ID, away-team ID and timezone-aware kickoff must match exactly one fixture in the selected competition/season source snapshot.
2.3. Zero or multiple matches means UNRESOLVED / NOT EXECUTED for that fixture.
2.4. Retain provider match ID, competition, source URL and timezone metadata.
2.5. Do not silently substitute another fixture, season, reversed home/away pairing or approximate kickoff.

## 3. Run1 / Run2-L dependency audit

3.1. Separate estimators, configurations or random seeds do not prove independent evidence.
3.2. Record match IDs used by every pathway and compare them across Run1 and Run2-L.
3.3. Report overlapping records and source-feed overlap explicitly.
3.4. If overlap exists, label the evidence dependency as DEPENDENT_OVERLAPPING_EVIDENCE; do not describe the run as independently evidenced.
3.5. Run2-L must still preserve its required independent reconstruction workflow. A match-ID overlap audit is a minimum diagnostic, not proof of complete independence.

## 4. AMD257 boundary

4.1. AMD257 is a score-results-only estimated-rate pathway.
4.2. It does not constitute execution of the four-engine orchestrator.
4.3. It does not ingest confirmed lineups, player minutes, injuries, xG, chance quality, coach regimes, tactical events or substitution effects unless a separately validated source adapter supplies them.
4.4. It does not create an exact stadium-local T−10 snapshot merely by fetching a periodic league snapshot.
4.5. Its output must retain the status EXECUTED_ESTIMATED_RESULTS_ONLY and the explicit unknown/partial domains.
4.6. It must not be used as a substitute for contract58321_engine.execute_integrated_engines.

## 5. Four-engine parameter lineage

5.1. Passing manifest metadata validation does not authenticate a publisher or prove that a numerical parameter was derived from the cited evidence.
5.2. Until an audited feature-construction adapter binds each numerical parameter to record IDs, transformation, unit, cutoff, uncertainty and named engine consumer, input-to-parameter lineage remains PARTIAL / NOT VERIFIED.
5.3. No unverified parameter may be represented as a learned or validated coefficient.
5.4. The four engines remain separate; no averaging or blending without a shared chronological out-of-sample calibration.
5.5. A failed gate blocks only the affected release; strongest honest partial evidence and unresolved fields must remain visible.

## 6. Free-only infrastructure

6.1. No paid API plan, paid data provider, paid hosting tier, paid credit or paid external service may be introduced.
6.2. If a source requires a token, subscription or non-free tier, it must be marked optional and not treated as an always-available free route.
6.3. OpenLigaDB community data must retain its source-quality/coverage limitations.

## 7. Mandatory AMD258 acceptance gates

- Completed-response T−10 regression test passes.
- Exact fixture-pairing/kickoff regression tests pass.
- Existing full repository test suite passes.
- Python compile check passes.
- Container build passes.
- No regression to AMD253 adaptive support, AMD254 four-engine orchestration or AMD255 evidence gate.
- No claim of production deployment until the deployed service revision is verified.
- No claim of predictive improvement without chronological out-of-sample evaluation.

## 8. Current status at branch publication

- Code changes: implemented in the AMD258 branch.
- Regression tests: added.
- GitHub Actions push run for head commit c0fd33e9921b0cbe2369c4e247829d45dcbc53b5: SUCCESS (compileall, pytest, container build).
- Pull-request run: separately tracked; do not infer it from the push run.
- Main-branch merge: NOT EXECUTED.
- Render production deployment of AMD258: NOT EXECUTED / NOT VERIFIED.
- Real-match end-to-end four-engine execution: NOT VERIFIED.
- Predictive improvement: NOT ESTABLISHED.

END AMD258
