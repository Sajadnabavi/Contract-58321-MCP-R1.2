# AMD361 — Mandatory complementary Run2-L output

Status: additive contract amendment; implementation is fail-closed and requires CI/merge/runtime verification.

## Permanent invariant

Run2-L must produce its own independently acquired, independently analysed, independently simulated full 1/X/2 probability vector. Its complementary selection stage then removes class `1` (home-team win) unconditionally and compares only `X` (draw) against `2` (away-team win).

This is not a copy of Run1, not a forced opposite pick, and not a Double Chance calculation.

## Required calculation

Given Run2-L probabilities (p_1,p_X,p_2), validate that all three are finite, in [0,1], and sum to 1. Then:

- surviving mass (m = p_X + p_2)
- conditional draw probability (q_X = p_X/m)
- conditional away-win probability (q_2 = p_2/m)
- output 2 = X when (q_X ≥ q_2); otherwise output 2 = 2

If (m=0), malformed probabilities are supplied, or upstream independent server-consumption gates fail, the complementary output is BLOCKED/PARTIAL. It must never fall back to class 1 or invent values.

## Required audit record

Persist the full pre-Hard-Zero vector, removed class `1`, retained classes [`X`, `2`], surviving mass, normalized conditional vector (with class 1 exactly zero), selected class, runner-up, margin in percentage points, selection basis, independent Run2-L server run ID, payload hash, model version, acquisition/analysis IDs, evidence and parameter lineage, and Monte Carlo seed/sample metadata.

## Numeric integrity and downstream use

The Run2-L probabilities are not recomputed from Run1. Run1 is frozen before Run2-L acquisition. All previously mandatory evidence, tactical, player-matchup, goalkeeper, opponent-attack, draw-pathway, calibration, Monte Carlo, and consumer-lineage gates remain in force. AMD361 adds the selection invariant; it does not mark missing engines as executed or waive any upstream acceptance criterion.

Double Chance remains separately gated and must not be inferred to be calibrated by the X-vs-2 conditional comparison.

## Regression requirements

Tests cover:
1. away win selected when its conditional X-vs-2 probability is larger;
2. draw selected when its conditional probability is larger;
3. exact tie deterministically resolves to draw;
4. caller cannot change the removed class away from home win;
5. zero surviving X+2 mass fails closed.

## Release gate

This change is not accepted merely because a commit or PR exists. Acceptance requires CI passing, merge to main, deployment/live health, and a real fixture execution with independent Run1 and Run2-L server acknowledgements and a persisted AMD361 selection audit.
