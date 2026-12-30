# AMD272 — Unified Joint Score Probability and Model-Fusion Architecture

**Authority:** Additive to R5.43 and every inherited AMD requirement; zero deletion, zero skip, zero fabrication, full inheritance, independent Run1/Run2-L, numerical consumption, and evidence-lineage integrity remain mandatory.

## Purpose

Prevent the exact-score engine and 1/X/2 decision engine from producing unexplained probability disagreements. Establish one canonical joint score distribution per run as the only source from which exact-score and 1/X/2 outputs are derived.

## Canonical mathematical contract

For each run, construct a nonnegative joint distribution q(i,j) over home goals i and away goals j, with explicit support and omitted-tail mass epsilon.

- P(1) = sum q(i,j) for i > j, plus any explicitly bounded/allocated tail contribution.
- P(X) = sum q(k,k) over every supported k, plus any explicitly bounded/allocated tail contribution.
- P(2) = sum q(i,j) for i < j, plus any explicitly bounded/allocated tail contribution.
- The most likely exact score is argmax q(i,j).
- All released probabilities must be finite, nonnegative, and sum to one within declared numerical tolerance.
- Tail mass must never be silently discarded or redistributed without an explicit method and error bound.

Where a finite score grid is used, the implementation must either expand until the residual tail is below the declared tolerance and expose the resulting approximation bound, or use an exact full-support distribution. It must not claim exact equality when only a truncated grid is available.

## Model ensemble

Advanced candidate components may include dynamic hierarchical Bayesian state-space models, bivariate count/coupla dependence, temporal event-process models, player-level models, temporal/deep-learning models, and outcome-specialist models. These components are NOT automatically eligible for fusion.

A component may enter the production Bayesian/model-averaging ensemble only after:
1. It produces a well-defined joint score distribution or a mathematically valid mapping into the canonical joint distribution.
2. It is trained without future-data leakage.
3. It passes chronological walk-forward/out-of-sample evaluation against declared baselines.
4. It has adequate sample size, uncertainty, source lineage, and calibration evidence.
5. Its incremental value is demonstrated by ablation and paired evaluation.
6. Its ensemble weight is estimated only from eligible historical validation data and is frozen before the target fixture cutoff.

Uncalibrated specialist outputs remain diagnostics and MUST NOT be averaged into a released forecast. No arbitrary draw uplift, forced outcome, or hand-tuned coefficient is permitted.

## Run isolation

Run1 and Run2-L each construct their own joint distribution, parameters, evidence, calibration context, and execution identity. Run2-L must restart from its independent evidence package and may not inherit Run1 probabilities or latent state. The existing Run2-L hard-zero/conditional-selection contract remains applied only after its complete independent pre-hard-zero distribution is calculated.

## Mandatory reconciliation gate

For each run, persist:
- full score grid/support and tail mass;
- score-grid-derived 1/X/2 masses;
- any exact/full-support reference vector and component-wise discrepancy;
- declared tolerance and mathematically justified tail/error bound;
- top exact score and top aggregated class;
- normalization and non-negativity checks;
- calibration and model-fusion eligibility;
- Run1/Run2-L execution fingerprints and independence audit.

If a discrepancy exceeds the justified numerical/tail bound, fail closed for that run and identify the mismatch. Do not silently substitute, renormalize an invalid vector, or force agreement.

## Acceptance and rollout

This amendment is **REGISTERED / IMPLEMENTATION IN PROGRESS**, not production accepted. The initial code/test slice validates aggregation from an explicit joint score grid. Full production acceptance additionally requires wiring the gate into every active engine and output route, integrating only qualified calibrated components, regression tests for all existing AMD requirements, real-match evidence, and chronological holdout evaluation. Synthetic tests alone do not prove forecast skill.
