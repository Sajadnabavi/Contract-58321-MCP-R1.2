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

The validated packages are input to AMD263's existing acquisition → five-match analysis → payload engineering → remote simulation sequence. Four engines remain separately identifiable; no uncalibrated cross-engine blending is permitted. Hashing proves identity/integrity only, not analytical correctness or server consumption. Server consumption requires a matching server acknowledgement/run ID, payload hash, model version, and returned probability vector.

Package validation alone is NOT prediction execution. A successful GitHub Action, package commit, HTTP health check, or Render process health is not proof that four engines consumed the packages.

## Scope and safety

- Forecast scope is 90 minutes plus stoppage time only; extra time and penalty shootouts are excluded.
- T−10 is exactly ten minutes before kickoff in the stadium-local timezone. If exact capture is unavailable, label PARTIAL; do not relabel an ordinary API retrieval as T−10.
- No paid providers, Render upgrades, databases, or credits.
- Preserve all existing contract evidence gates, independent Run1/Run2-L requirements, and additive/no-deletion policy.

## Implementation files

- `contract58321_chatgpt_evidence.py`: strict package and independent-pair validator.
- `test_contract58321_chatgpt_evidence.py`: schema, independence, venue, and UNKNOWN/zero tests.
- `contract58321_dual_run_orchestrator.py`: existing AMD263 state machine; adapters must supply the validated ChatGPT-authored package data and still pass all server-consumption gates.
