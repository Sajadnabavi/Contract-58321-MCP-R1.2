# AMD388 — Behavioral, Strength and Tactical Numeric Probability Consumption

Status: additive implementation contract; no forecast-release authorization.

## Binding requirement

Behavioral, tactical, strength/context, league/team DNA, player/lineup and coach/bench components are forecast inputs, not descriptive report fields. For every engine and independently for RUN1 and RUN2L, every component must have a verified numeric value, provenance source IDs, feature hash, and a coefficient fitted and validated on chronological rolling-origin data. The coefficient artifact is scoped to the exact engine and run. The effects alter the 1/X/2 class log-probabilities and are normalized as a probability vector.

## Required feature families

The implementation schema requires: league/team DNA strength; opponent-adjusted recent form; home advantage; chance access and conversion; equalizer access and conversion; lead protection and lead-loss hazard; draw recovery; late equalizer hazard; score-state transitions; player/lineup availability; coach/bench tactical response; and phase-specific performance.

## Non-negotiable controls

- No missing, UNKNOWN, partial, inferred, or synthetic feature is converted to zero or a default.
- No coefficient is hand-authored for production. Coefficients must be trained on real, chronologically ordered, pre-kickoff evidence and pass a minimum 100-match holdout gate.
- Separate artifacts are required for all 4 engines × 2 runs (8 scoped coefficient artifacts); Run1 coefficients/features cannot be silently reused by Run2-L.
- Features are normalized using training-only means/scales; holdout data cannot influence fitting or preprocessing.
- All class effects are applied in log-probability space, preserving valid probability mass without quota-forced draws.
- The eight resulting engine/run vectors remain subject to AMD340 chronological fusion calibration and the existing ≤2 percentage-point Run1/Run2-L release-consistency rule.
- This module's tests use synthetic fixtures solely to test arithmetic and fail-closed behavior. They are not real-match evidence, trained coefficients, or release approval.

## Integration work still required

The existing engine orchestrator must construct all 15 features from accepted evidence independently for each run, fit/resolve the eight production coefficient artifacts, invoke this transform on each of the eight raw engine vectors, and pass only the transformed vectors to AMD340 fusion. Until that integration and real chronological validation are executed, prediction release remains blocked.
