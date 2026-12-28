# AMD302 — Mandatory automatic recalibration audit and draw-aware selection

Status: IMPLEMENTED IN SOURCE / PENDING CI AND LIVE ACCEPTANCE

## Scope
This amendment is additive. It does not delete or weaken prior AMD requirements, engine gates, evidence lineage, Run1/Run2-L independence, or the Double Chance lock.

## Mandatory automatic selection policy
After a complete 1/X/2 vector is validated:
1. If |P(1)-P(X)| <= 0.02, select X.
2. If |P(2)-P(X)| <= 0.02, select X.
3. The 2pp boundary is inclusive.
4. If |P(1)-P(2)| <= 0.02, select X only when a separately evidenced draw pathway support flag is true.
5. The same draw-vs-surviving-win rule is reapplied to Run2-L after hard-zeroing the Run1 class. A hard-zeroed class cannot be restored as the second pick.

## Calibration policy
Every execution must emit a calibration-readiness audit. A statistical calibrator is accepted only with a registered chronological holdout record whose calibration Brier score and Log Loss both beat the corresponding baseline, with a non-empty holdout and holdout start later than training end. Missing or invalid records are explicitly NOT_STATISTICALLY_CALIBRATED / REJECTED. No calibration coefficient, probability adjustment, or historical outcome is fabricated. This readiness audit does not itself fit or apply a calibrator.

## Audit fields
Selection returns policy ID, normalized vector, absolute gaps, inclusive boundary, draw-support flag, reason, and selected class. Calibration audit reports readiness, validation ID if present, and whether raw probabilities were preserved.

## Acceptance boundary
Source changes are not production acceptance. Required: unit tests, full existing suite, CI, real evidence packages for both runs, four-engine consumption, chronological calibration fitting/validation, and live runtime verification. Do not claim the prediction is statistically calibrated merely because the selection rule ran.
