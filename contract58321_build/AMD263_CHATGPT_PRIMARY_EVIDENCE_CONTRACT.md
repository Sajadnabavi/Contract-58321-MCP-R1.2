# AMD263 — ChatGPT Primary Analyst Evidence Contract

Status: additive implementation amendment for Contract 58321 / repository R1.2.
Policy: ADDITIVE, ZERO-DELETION, ZERO-SKIP, NO-FABRICATION, FREE-ONLY.

## Architectural decision

ChatGPT's match-by-match analysis is the primary analytical producer. For each fixture it must inspect at least five eligible previous matches per team and construct a structured, traceable evidence package. External providers (Football-Data.org, OpenLigaDB, API-Football, Open-Matchday, StatsBomb Open Data, or other permitted free sources) are supplementary sources used to retrieve, cross-check, and enrich observations. They are not the sole authority and must not be used to block all defensible analysis merely because one API lacks a field.

This does not mean model-internal memory or intuition is evidence. Every factual observation must cite an identifiable source and retrieval time. Estimates are allowed only when their inputs and method are explicit, with sample size and uncertainty. Unsupported fields remain UNKNOWN and must never be converted to zero.

## Separate output packages

- RUN1 package: at least five immediately preceding all-venue matches for the home team and five for the away team. The analysis must explicitly list every consumed match ID and its derived feature IDs.
- RUN2L package: a fresh acquisition/analysis chain, at least five recent home matches for the home team and five recent away matches for the away team. The package must contain newly reconstructed evidence-record IDs and newly derived feature IDs. It may reconcile prior validated evidence as context, but must not reuse Run1-derived outputs as independent Run2-L calculations or double-count shared observations.
- Both packages carry separate acquisition_id, analysis_id, evidence_record_ids, raw payload hashes, source ledger, samples, derived features, parameter lineage, methods, sample sizes, and uncertainty.
- Run1's frozen 1/X/2 class is passed to the existing Run2-L Hard-Zero stage only after Run1 is frozen. Run2-L must first produce its own complete pre-Hard-Zero 1/X/2 vector.

## Parameter semantics

Allowed status values are REAL, VERIFIED_DERIVED, ESTIMATED, and UNKNOWN.
- REAL: directly observed source fact.
- VERIFIED_DERIVED: reproducible arithmetic/feature derived from identified REAL records.
- ESTIMATED: documented method, input records, positive sample size, uncertainty, and validation status.
- UNKNOWN: value must be null; no zero imputation or hidden default.

Each forecast-usable parameter must map to a derived feature and evidence_record_ids. A parameter with UNKNOWN status cannot enter numerical engine payloads. Descriptive tactical/player/behavior features may be reported, but they must not alter forecast probabilities unless the applicable coefficient/transform has passed the contract's chronological validation gate.

## Engine handoff and execution truth

The MCP server now exposes `contract58321_execute_analyst_packages`. It accepts separate RUN1 and RUN2L packages plus the typed four-engine execution payloads and evidence manifest. Before invoking the existing four-engine boundary, it:
- validates independent acquisition/analysis IDs and disjoint evidence-record IDs;
- checks source URLs, raw hashes, retrieval/publication timestamps, and match samples against the engine manifest;
- verifies each forecast-usable parameter's declared engine/run/payload path and exact bound numeric value;
- verifies that parameter evidence IDs are assigned to the corresponding engine consumer and payload binding;
- delegates to the existing strict four-engine executor, which validates the manifest, payload hashes, source links, and typed inputs.

The tool returns the numerical engine result in the same MCP response. That is evidence of execution by the server request; it is not evidence that the underlying estimates are well-calibrated. No uncalibrated cross-engine blending is permitted.

The engine evidence gate now records `PARTIAL_T10_UNAVAILABLE` when no exact T−10 snapshot is supplied, instead of blocking every otherwise eligible run. A supplied but mistimed T−10 snapshot is rejected. All source retrieval/publication and match eligibility checks remain in force.

Package validation alone is NOT prediction execution. A successful GitHub Action, package commit, HTTP health check, or Render process health is not proof that four engines consumed the packages. No live real-fixture execution is claimed until this new tool is called with genuine packages and the returned engine result is captured.

## Scope and safety

- Forecast scope is 90 minutes plus stoppage time only; extra time and penalty shootouts are excluded.
- T−10 is exactly ten minutes before kickoff in the stadium-local timezone. If exact capture is unavailable, label PARTIAL; do not relabel an ordinary API retrieval as T−10.
- No paid providers, Render upgrades, databases, or credits.
- Preserve all existing contract evidence gates, independent Run1/Run2-L requirements, and additive/no-deletion policy.

## Implementation files

- `contract58321_chatgpt_evidence.py`: strict package, independence, and exact parameter-to-engine-input binding validator.
- `test_contract58321_chatgpt_evidence.py`: schema, independence, venue, UNKNOWN/zero, and payload-binding tests.
- `contract58321_mcp_server.py`: `contract58321_execute_analyst_packages` validates both packages against the engine manifest and invokes the four-engine executor.
- `contract58321_evidence.py`: exact T−10 is a qualified status; absent capture yields PARTIAL rather than a global stop.
