# AMD327 — draw-state event transition integrity

## Finding

The AMD270 event parser checked that a goal carried a valid `score_state_after` label and that the label sequence was continuous. It did not independently verify that the scoring actor could cause that transition. A malformed or misattributed event could therefore be internally continuous while representing an impossible score-state change.

## Additive correction

AMD327 hardens event-timeline ingestion without changing forecast parameters or output probabilities:

- Every event must be a mapping with a unique, non-empty event ID.
- Event timestamps must be finite, in-range and non-decreasing.
- Every goal scorer must resolve to the declared team or opponent.
- The next score state is derived from the prior state and scoring actor; provider labels that disagree are rejected.
- Existing provenance, complete-timeline, chronological sample, venue, five-match and coefficient-validation gates remain intact.

## Regression coverage

Adds tests for impossible goal transitions, unidentified goal scorers and duplicate event IDs. Existing valid timeline fixtures remain valid.

## Acceptance boundary

This validates internal consistency of supplied event records only. It does not prove event-feed completeness, provider publication time, pre-kickoff availability, exact fixture UTC, stadium-local T−10, model calibration, or numeric consumption by the production forecast. No probabilities or coefficient registries are changed. The full Contract remains blocked until those independent evidence and acceptance gates pass.
