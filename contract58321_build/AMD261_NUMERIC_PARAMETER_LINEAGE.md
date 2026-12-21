# Contract 58321 — AMD261 Numeric Input-to-Evidence Lineage
Date: 2026-12-21
Base: R5.43 / AMD194–AMD260; MCP R1.2
Policy: additive / zero-deletion / zero-skip / zero-fabrication / free-only

## Defect
AMD255's manifest gate checked source metadata, required evidence domains, match counts, T−10 metadata and engine-consumer record references. It did not prove that the actual numeric values passed to the four engines matched the cited evidence records. A caller could cite valid records while supplying unrelated lambdas or tactical effects.

## Correction
1. Added `contract58321_lineage.py` to enumerate match-driving numeric inputs for all four branches:
   - native score core;
   - scoring/conceding pathways and each signal effect/uncertainty;
   - event/player/coach/bench pathways, state effects and interventions;
   - stateful baseline rates, effects, interventions and state-conditioned effects.
2. Before any engine execution, the public orchestrator now requires one binding for every enumerated numeric input.
3. Each binding must match the exact runtime parameter path, numeric value, consumer and unit.
4. Every binding must cite one or more eligible evidence record IDs; at least one referenced record must match the exact field path, consumer and numeric value.
5. Every binding also records transformation, uncertainty and dependency group.
6. Missing, extra, duplicate, non-finite, mismatched or unresolved bindings fail before the numerical engines are invoked.
7. Run1/Run2-L shared record IDs and shared dependency groups are exposed. A seed change or different parameterization does not establish independent evidence.
8. The engine output now carries parameter-lineage QC and retains the calibration boundary.

## Regression coverage
Added tests for:
- full binding coverage across every numerical input in all four engines;
- exact value equality;
- missing parameter bindings;
- unresolved evidence record IDs;
- Run1/Run2-L dependency-group overlap.

## Limits
- This validates caller-supplied record-to-parameter binding and exact value equality; it does not cryptographically authenticate source publishers or independently prove that a claimed transformation was honestly performed.
- Real acquisition adapters must construct these parameter records from fetched evidence. Hand-authored metadata is not an acquisition system.
- Run2-L remains unqualified as independent if record or dependency overlap is detected.
- Chronological predictive calibration remains a separate requirement.
- No paid infrastructure, provider or credits are introduced.

## Latest CI verification
The branch-head CI run on 2026-12-21 passed the full 152-test suite, Python compileall, live StatsBomb historical-source smoke, and Docker image build. This validates software and the one historical source adapter; it does not prove a future real fixture's full four-engine evidence completeness.

## Acceptance
The complete repository CI must pass on the final branch head. Production deployment and a real fixture's end-to-end four-engine execution remain separate verification gates.

END AMD261
