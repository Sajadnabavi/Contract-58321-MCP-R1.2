# AMD291 — Advanced Team Analysis and Posterior-Predictive Uncertainty

## Purpose
Add a reproducible Gamma-Poisson posterior-predictive diagnostic that quantifies
parameter uncertainty and score sampling noise from verified historical goals.
This is a supplemental diagnostic, not a released fixture prediction.

## Current limitations confirmed in main
- The free OpenLigaDB feature builder is results-only and documents the absence
  of opponent-strength adjustment, xG/chance quality, lineups, player minutes,
  injuries, coach and tactical observations.
- Four numerical engine inputs are caller-supplied typed payloads. Hash and
  evidence-ID binding proves payload provenance, not correctness of raw-data
  feature derivation or coefficients.
- The stateful simulator is a scenario/hazard engine with explicit caller
  effects, not an empirically fitted event model.
- Cross-engine fusion is disabled until common chronological holdout calibration.

## Implemented diagnostic
For each run's own observed home-team and away-team goals-for sample:
- posterior rates are Gamma(prior_shape + goals, prior_rate + matches);
- every replicate draws fresh rates from those posteriors, then Poisson goals;
- reports posterior means, variances, 90% Monte Carlo intervals, score intervals,
  scoreline mass, 1/X/2 diagnostic frequencies, RNG identity, sample counts,
  and class-specific MCSE;
- rejects empty/invalid samples and simulation counts below 1,000;
- labels the result forecast_release_eligible=false.

## Explicit boundaries
This diagnostic does not model opponent quality, defensive matchup, venue,
league strength, xG, player availability, event timelines, tactics, score-state
hazards, or correlated goals. It cannot replace Run1/Run2-L full engine execution,
calibrated draw pathways, or chronological release gates. The Gamma prior is an
explicit assumption and requires sensitivity analysis before downstream use.

## Required next qualification
1. Add verified opponent-adjusted attack/defence and league/venue hierarchical
   features from raw match rows.
2. Acquire event/shot/lineup/player/coach inputs from independent sources and
   preserve exact row-level lineage.
3. Fit non-zero effects only on chronological training data; validate on
   untouched holdout with Brier, LogLoss, reliability and confidence intervals.
4. Test feature ablations, opponent-strength sensitivity, calibration drift,
   and cross-league transfer before allowing coefficients into four engines.
5. Keep Run1 and Run2-L independent in acquisition, priors, posterior, RNG,
   execution IDs and feature payloads.

## Acceptance
Unit tests establish deterministic numerical behavior only. They do not prove
real-match accuracy, calibration, or production release.
