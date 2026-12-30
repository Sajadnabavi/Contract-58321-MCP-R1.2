# AMD361 — Mandatory complementary Run2-L output

Status: additive contract amendment. The selector and regression suite are implemented on the PR branch; CI, merge, deployment, and real-fixture acceptance remain separate release gates.

## Permanent invariant

Output 1 is the selected class from the independently executed Run1 (1, X, or 2). Run2-L must independently reacquire evidence, independently analyse and simulate, and produce its own complete 1/X/2 probability vector. Output 2 is complementary to Output 1: exclude the class selected by Run1, then compare only the other two classes using Run2-L probabilities.

| Run1 output | Excluded from Run2-L | Run2-L comparison for Output 2 |
|---|---|---|
| X | X (draw) | 1 vs 2 |
| 1 | 1 (home win) | X vs 2 |
| 2 | 2 (away win) | 1 vs X |

This rule is conditional comparison, not a forced opposite pick, not a copy of Run1, and not a Double Chance calculation.

## Required calculation

Given Run2-L probabilities (p_1,p_X,p_2) and Run1 selected class (c):

- Retained classes (R = {1,X,2} \\setminus \\{c})
- Surviving mass (m = \\sum_{k \\in R}p_k)
- For each retained class (k), conditional probability (q_k=p_k/m)
- Excluded class conditional probability is exactly zero.
- Output 2 is the retained class with the larger conditional probability. An exact tie is deterministically resolved in favor of X when X is among the retained classes; otherwise stable class order is used.

If (m=0), probabilities are malformed, or independent Run2-L server-consumption gates fail, Output 2 is BLOCKED/PARTIAL. It must never fall back to the excluded class or invent values.

## Required audit record

Persist Run1 selected class, the full pre-exclusion Run2-L vector, excluded class, retained classes, surviving mass, normalized conditional vector, selected class, runner-up, margin in percentage points, selection basis, independent Run2-L server run ID, payload hash, model version, acquisition/analysis IDs, evidence and parameter lineage, and Monte Carlo seed/sample metadata.

## Numeric integrity and downstream use

Run2-L probabilities are not recomputed from Run1. Run1 is frozen before Run2-L acquisition. All previously mandatory evidence, tactical, player-matchup, goalkeeper, opponent-attack, draw-pathway, calibration, Monte Carlo, and consumer-lineage gates remain in force. AMD361 adds the complementary selection invariant; it does not mark missing engines as executed or waive any upstream acceptance criterion.

Double Chance remains separately gated and must not be inferred to be calibrated by the complementary two-class comparison.

## Regression requirements

Tests cover all three Run1 branches (X excludes X; 1 excludes 1; 2 excludes 2), both possible survivor outcomes where relevant, exact tie-breaking, invalid exclusion, and zero surviving mass.

## Release gate

A commit or PR alone is not acceptance. Require passing CI, merge to main, deployment/live health, and a real fixture execution with independent Run1 and Run2-L server acknowledgements and a persisted AMD361 selection audit.
