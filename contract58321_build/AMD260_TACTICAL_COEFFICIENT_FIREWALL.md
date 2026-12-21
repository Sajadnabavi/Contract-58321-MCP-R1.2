# Contract 58321 — AMD260 Tactical Coefficient Validation Firewall
Date: 2026-12-21
Base: R5.43 / AMD194–AMD259; MCP R1.2
Policy: additive / zero-deletion / zero-skip / zero-fabrication / free-only

## Defect
The score-pathway signal adapter already required chronological coefficient validation for non-zero effects. The event/player/coach/bench runtime and stateful tactical runtime, however, accepted non-zero caller-supplied tactical log-rate effects after provenance and finite-number checks without requiring a validated coefficient model and later holdout performance.

This created inconsistent standards between branches and allowed unvalidated numeric tactical effects to alter Monte Carlo outcomes.

## Correction
1. Event runtime TacticalIntervention now requires model ID, validation ID, training cutoff, later holdout start, positive holdout sample size, baseline/model Brier and baseline/model Log Loss whenever any access, conversion or prevention effect is non-zero.
2. Stateful Effect and Intervention apply the same firewall.
3. Stateful non-zero home-leading, home-trailing or level-state effects require their own per-state validation metadata.
4. Holdout must begin strictly after training end.
5. Metrics must be finite and nonnegative.
6. Both Brier and Log Loss must improve against baseline. Otherwise the coefficient is rejected before simulation.
7. Zero-effect baseline configurations remain valid; no unsupported non-zero effect is silently consumed.

## Regression coverage
Added tests for:
- non-zero event tactical effects without validation being rejected;
- non-zero stateful player/team effects without validation being rejected;
- non-zero state-conditioned effects without validation being rejected;
- valid chronologically separated holdout metadata accepted;
- existing post-cutoff rejection remains effective.

## Limits
- This is a fail-closed coefficient firewall, not proof that caller-supplied metrics or IDs are authentic.
- It does not fit coefficients, ingest tactical evidence or authenticate publishers.
- It does not establish predictive improvement for Contract 58321 as a whole.
- No paid infrastructure or data service is added.

## Acceptance
Full CI must pass on the final branch head. Real-match input-to-parameter lineage and production activation remain separate gates.

END AMD260
