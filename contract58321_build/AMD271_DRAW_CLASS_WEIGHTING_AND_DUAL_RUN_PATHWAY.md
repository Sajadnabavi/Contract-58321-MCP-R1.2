# AMD271 — Evidence-Based Draw-Class Weighting for Run1 and Independent Run2-L

**Authority:** Additive amendment to canonical Contract 58321 R5.43 / AMD194–AMD255 and all applicable later amendments (including AMD256–AMD270).  
**Policy:** ADDITIVE / ZERO-DELETION / ZERO-SKIP / ZERO-FABRICATION / ZERO-SILENT-DEFAULT / FULL-INHERITANCE / INDEPENDENT-RUNS / NUMERIC-CONSUMPTION / EVIDENCE-LINEAGE-INTEGRITY.  
**Scope:** Every future Contract 58321 fixture prediction; both Run1 and Run2-L. Forecast horizon remains 90 minutes plus stoppage time only.

## 1. Mandatory draw-class treatment

Draw is a first-class outcome pathway, not a residual class and not merely the exact-score 0-0/1-1 mode. Both Run1 and Run2-L MUST explicitly reconstruct, calculate, and consume draw-relevant evidence and parameters before selecting 1/X/2. A draw being the most likely exact score (for example 1-1) is not by itself proof that aggregate class X is the most probable; the full draw class is the sum of every k-k scoreline over the complete/adaptively expanded score space.

The purpose is to prevent systematic underweighting of X when the evidence supports draw persistence, low conversion, limited equalizer access, lead protection, or tactical score-state stabilization. This amendment does NOT authorize an arbitrary draw multiplier, manual probability boost, forced draw selection, or fabricated coefficients.

## 2. Required independently estimated pathways in EACH run

Each run MUST independently derive, with explicit method, eligible sample, uncertainty, source IDs, and downstream consumer:

1. Draw persistence / retention after the score becomes level.
2. Equalizer access: ability to create a credible equalizing chance while trailing.
3. Equalizer conversion: conversion conditional on equalizer-quality chances, distinct from access.
4. Lead protection / probability of retaining a lead.
5. Draw recovery: probability and mechanism of returning to level after conceding first.
6. Late equalizer hazard, with time-window and score-state definitions.
7. Score-state transition rates: level→lead, lead→level, lead→two-goal lead, trailing→level, and trailing→win, without conflating comeback-to-draw with comeback-to-win.
8. Draw scoreline distribution, including 0-0, 1-1, 2-2, 3-3 and every higher k-k outcome in the full score support.

Where verified event timelines, shot/chance quality, lineups, player minutes, substitutions, red cards, penalties, or tactical-state observations are unavailable, the affected pathway MUST be UNKNOWN / NOT EXECUTED or use a clearly separated ESTIMATED_VALID method with traceable inputs and uncertainty. Final scores alone MUST NOT be represented as proof of event-level equalizer access/conversion or score-state transitions.

## 3. Run1 and Run2-L isolation

- Run1 derives all draw pathways from its own qualifying evidence package and freezes exactly one 1/X/2 class according to the governing root selection rule.
- After Run1 Freeze, Run2-L MUST restart acquisition, feature reconstruction, pathway estimation, priors, parameters, model state, random-number generator, execution ID, and numerical simulation from its own independent evidence chain.
- Run2-L uses at least five recent home matches for the home team and at least five recent away matches for the away team, subject to the canonical evidence and cutoff rules.
- Run2-L MUST NOT inherit Run1 probabilities, draw weights, pathway parameters, posterior values, features, scenarios, random state, or intermediate outputs.
- Run2-L MUST calculate its complete pre-Hard-Zero 1/X/2 vector, then remove exactly the Run1 frozen class and report the conditional distribution over the remaining two classes.
- The same mandatory draw-pathway completeness and calibration standards apply to both runs; neither run may substitute the other's evidence or parameter values.

## 4. Numerical integration and score-space integrity

Every pathway claimed EXECUTED must satisfy INPUT + METHOD + OUTPUT + CONSUMER. Each numeric parameter must be bound to a specific engine input and proven consumed by that engine. Draw probability MUST be computed from the full/adaptively expanded joint score distribution, summing all k-k cells; tail mass and omitted-mass tolerance must be checked. Where supported, reconcile the score-grid result against the independent Skellam 1/X/2 result. Do not truncate high-score draw support merely to simplify computation.

Pathway evidence may change goal-intensity dependence, state-transition hazards, or the joint score distribution only through documented, validated model mechanisms. Do not double-count the same match evidence across form, opponent strength, player effects, coach effects, venue effects, or draw pathways.

## 5. Calibration and selection safeguards

- Apply the existing AMD249 draw-pathway release guard and all existing AMD236B/AMD241/AMD242/AMD256 rules without weakening or replacing them.
- Draw-specific coefficients or weights require chronological out-of-sample validation, adequate sample disclosure, baseline comparison, Brier score, Log Loss, reliability/calibration evidence, and uncertainty. Synthetic tests or Monte Carlo convergence alone do not establish predictive validity.
- Report the full 1/X/2 vector before and after any validated pathway integration, draw-pathway contributions, parameter lineage, sample sizes, uncertainty, sensitivity, score-space tail checks, and exact consumer bindings.
- Preserve the existing <=3 percentage-point draw preference tie rule where applicable; it is a tie-break rule, not a substitute for draw modeling or calibration.
- If evidence or calibration is insufficient, do not claim a calibrated draw uplift. Mark the relevant pathways NOT EXECUTED / UNKNOWN, keep the output explicitly PARTIAL / NOT QUALIFIED, and retain AMD249's BLOCKED / NOT CALIBRATED release behavior for final Double Chance.

## 6. Required audit record per fixture

For each of Run1 and Run2-L, persist:
- distinct execution ID, cutoff, source ledger, match IDs, and evidence-package fingerprint;
- the qualifying match sample and exclusions;
- each draw-pathway's REAL_VALID / VERIFIED_DERIVED / ESTIMATED_VALID / UNRESOLVED status;
- method, sample size, uncertainty, parameter value, and engine consumer for every executed pathway;
- full draw-score mass and full 1/X/2 vector before/after pathway integration;
- Monte Carlo repetitions, independent RNG identity, observed frequencies, and actual MCSE (if Monte Carlo ran);
- sensitivity to removing individual matches and to defensible parameter uncertainty;
- calibration status and AMD249 release decision.

## 7. Acceptance statement

AMD271 is a mandatory normative requirement for every future Contract 58321 prediction. Registration of this document does not, by itself, prove runtime implementation, numerical consumption, calibration, or production acceptance. Code changes, tests, real-match evidence, and engine traces must separately demonstrate those claims. Existing root and amendment requirements remain in force in full.
