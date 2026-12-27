# Contract 58321 — repeated Double Chance 12 audit (AMD268)
Date: 2026-12-27
Base audited: main `c91a3061e5a687c7d89acafcb56bced16881909a`
Scope: repeated 12 unions and missing draw selections in approximately ten assistant-produced forecasts on 2026-12-27.

## Executive finding

The repeated `12` pattern is consistent with a structural limitation in the results-only scoring baseline, compounded by a release/reporting defect. It is not evidence that every match should have been predicted as a draw.

## Verified source-level causes

1. **AMD257 is a score-only independent-Poisson baseline.** It estimates attack and opponent concession from prior goals using Gamma-Poisson shrinkage, geometrically combines them into expected-goal rates, and passes those lambdas to the native score model. It has no event-derived draw persistence, equalizer access/conversion, lead protection, draw recovery, late equalizer hazard, or score-state transition inputs.
2. **Run1's <=3 percentage-point draw preference is narrow by design.** It selects X only when the full 1/X/2 max-minus-min spread is <=0.03; otherwise it selects the largest class. It is not a general draw-probability guard.
3. **Run2-L selects the larger of the two surviving conditional classes after Hard-Zero.** The current native selector only prefers X on an exact survivor tie. When the remaining win class exceeds X, it selects that win class. Without numeric draw-pathway inputs, this is expected behavior for the current score-only model, not proof that draw behavior was analyzed.
4. **The union was surfaced despite being diagnostic-only.** AMD257 returned a concrete `double_chance_union` list while simultaneously setting `authorization=DIAGNOSTIC_ONLY_NOT_FULL_CONTRACT_EXECUTION` and `contract_release_gate=BLOCKED_PARTIAL_BASELINE`. This schema/reporting ambiguity allowed a diagnostic `12` candidate to be presented as a final contract Double Chance result. This is the directly fixable defect addressed by AMD268.
5. **AMD267 does not yet solve probability bias.** PR #15 adds provenance-aware descriptive draw-pathway/coach-response features and tests, but its own PR description says those features are not numerically consumed by Run1/Run2-L and do not alter 1/X/2. It therefore cannot yet correct draw underestimation.
6. **A separate Run1 selector regression exists in the AMD263 orchestrator.** Open PR #10 documents a raw-argmax path that bypassed the inherited <=3pp preference. That fix is not part of the current main branch at the audited base.

## Recalled examples — diagnostic only, not verified execution evidence

The following assistant-produced values were recovered from prior conversation context. No corresponding raw result artifact or source-to-engine trace was available in this audit, so they must not be used as validated forecast records:

- Coventry City–Chelsea: Run1 29.00/22.88/48.12 (1/X/2), Run1=2; Run2-L pre-HZ 40.75/22.87/36.38; conditional after removing 2: 64.14/35.86 (1/X); Run2-L=1; candidate union=12.
- Arezzo–Vicenza: Run1 45.58/23.80/30.62, Run1=1; Run2-L pre-HZ 36.17/27.66/36.17; conditional after removing 1: X=43.34%, 2=56.66%; Run2-L=2; candidate union=12.
- Catanzaro–Empoli: Run1 46.60/23.57/29.83, Run1=1; Run2-L pre-HZ 56.05/20.97/22.97; conditional after removing 1: X=47.73%, 2=52.27%; Run2-L=2; candidate union=12.
- Cremonese–Ascoli (revised output): Run1 34.66/25.05/40.29, Run1=2; Run2-L pre-HZ 34.05/26.55/39.41; conditional after removing 2: 1=56.19%, X=43.81%; Run2-L=1; candidate union=12.
- Südtirol–Carrarese: Run1 33.50/25.04/41.46, Run1=2; Run2-L pre-HZ 36.58/24.88/38.54; conditional after removing 2: 1=59.51%, X=40.49%; Run2-L=1; candidate union=12.

These examples show the repeated structural pattern: one run selects a home/away win, then the other run selects the opposite win after Hard-Zero, leaving the union 12. They do not prove the true match outcomes or the correctness of any individual probability.

## AMD268 corrective action

- Preserve the original two selected classes and their union only as `candidate_union_diagnostic`.
- Set final `double_chance_union` to `BLOCKED_NOT_CALIBRATED` in the AMD257 results-only path.
- Add an explicit non-authorized release object and blocking reason codes for missing AMD249 calibration and missing AMD267 numeric consumption.
- Apply the gate at the imported `run_pipeline` entry and at `run_pipeline_by_names`'s underlying call, so both MCP and CLI paths receive the same release status.
- Add regression tests for candidate preservation, fail-closed output, missing candidates, and idempotence.

## What this fix does not claim

- It does not force X by quota.
- It does not improve the underlying 1/X/2 probability model or prove that any draw probability should increase.
- It does not claim AMD267 parameters are consumed numerically.
- It does not claim AMD249 draw calibration exists.
- It does not establish chronological Brier/Log Loss improvement, real-fixture four-engine execution, exact stadium-local T−10, or production deployment.
- The full ten-match list and final results were not recoverable in the available prior-conversation records; only the five examples above were available.

## Acceptance required after this PR

1. CI passes on the PR head.
2. Confirm AMD257 CLI and MCP call paths both report `double_chance_union=BLOCKED_NOT_CALIBRATED` while retaining the candidate union under a diagnostic-only key.
3. Merge/deploy before treating the guard as active in production.
4. Separately complete AMD267 numeric parameter bindings for Run1 and independent Run2-L, and AMD249 chronological draw-specific calibration before enabling final Double Chance release.
