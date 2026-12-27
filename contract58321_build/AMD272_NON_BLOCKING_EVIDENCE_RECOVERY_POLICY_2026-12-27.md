# AMD272 — NON-BLOCKING EVIDENCE RECOVERY AND INDEPENDENT RUN EXECUTION
Date: 2026-12-27
Status: POLICY ADDENDUM — IMPLEMENTATION AND CI ACCEPTANCE REQUIRED
Applies to: Contract 58321, R5.43 / AMD194–AMD255 and all additive amendments.

## Root cause
The execution path conflated (a) missing a ready-made feature/provider payload with (b) having no defensible evidence. Fail-closed validation then prevented the whole forecast from proceeding. The results-only AMD257 path can estimate score rates from match results, but it does not reconstruct player/event/tactical evidence; AMD268 correctly blocks final Double Chance release until calibrated draw-pathway evidence is consumed. A software smoke test or results-only baseline must never be represented as full Contract 58321 execution.

## Mandatory recovery behavior
1. Missing one feature, source, player statistic, event timeline, or engine payload MUST NOT by itself terminate all other recoverable work.
2. For every missing feature, recover the five most recent eligible matches for the relevant team and independently derive all defensible values from match-level results/events/lineups/minutes available in those matches.
3. Run1 and Run2-L MUST each create a fresh, separate evidence-recovery and analysis chain. Run1 uses at least five immediately preceding matches per team regardless of venue. Run2-L uses at least five recent home matches for the home team and five recent away matches for the away team.
4. Derive values only from traceable observations or explicitly labelled evidence-based estimates. Each estimate records method, inputs, sample size, uncertainty, source IDs, chronology, and consumer binding.
5. If a value cannot be defensibly estimated, retain UNKNOWN for that field and continue every other independent module that has valid inputs. Never replace UNKNOWN with zero, a default, a fabricated average, or an unsupported coefficient.
6. Each engine/module reports its own status. EXECUTED requires INPUT + METHOD + OUTPUT + NUMERICAL CONSUMER. Partial execution must remain PARTIAL; synthetic tests are not match evidence.
7. Run1 emits one unconditional 1/X/2 class from its full-space distribution and freezes it. Run2-L independently calculates its full pre-Hard-Zero 1/X/2 vector, then removes only the frozen Run1 class and calculates the conditional vector. It must not renormalize or reuse Run1 parameters as a substitute.
8. Preserve all draw-pathway variables (draw persistence, equalizer access/conversion, lead protection, draw recovery, late equalizer hazard, score-state transitions) as independent numerical parameters. If event evidence is insufficient, mark those variables UNKNOWN and do not claim they were consumed.
9. Final Double Chance remains subject to AMD249/AMD268 calibrated release guards. A diagnostic union is not an authorized final recommendation.
10. Execute all recoverable stages in one invocation/response. Report only genuinely unexecutable components and exact reasons; do not stop the entire run merely because one component is unavailable.

## Required regression tests before implementation acceptance
- Missing player/event input does not suppress results-only score-rate calculations.
- Missing one provider does not suppress independent fallback providers.
- Run1 and Run2-L evidence IDs, samples, fingerprints, parameters, and RNG seeds are disjoint and independently auditable.
- Run2-L uses the required venue-specific five-match samples and calculates pre-Hard-Zero and post-Hard-Zero vectors.
- UNKNOWN fields are never numerically consumed or silently coerced.
- Every reported EXECUTED module proves input, method, output, and consumer.
- Partial results cannot bypass AMD249/AMD268 final draw-release guard.
- A forced provider outage still yields all independently recoverable outputs with precise PARTIAL/UNKNOWN labels.

## Non-claim
This policy document is not an implementation, test pass, deployment, calibration result, or authorization to release a forecast. Code changes and passing CI/regression tests are required before marking AMD272 implemented.
