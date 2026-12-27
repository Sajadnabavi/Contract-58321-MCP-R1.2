# AMD272 — Run2-L raw-pick preservation and strength/draw evidence boundary

**Status:** IMPLEMENTATION IN PROGRESS — NOT ACCEPTED / NOT DEPLOYED  
**Policy:** ADDITIVE / ZERO-DELETION / ZERO-SKIP / ZERO-FABRICATION / INDEPENDENT-RUNS / NUMERIC-CONSUMPTION.

## Verified source defect: Run2-L output semantics

The native `execute_pair` constructed the full independent Run2-L 1/X/2 distribution, called the selector, discarded that raw selection, and reported only the post-Hard-Zero conditional survivor as `run2l.hard_zero.selected`. The AMD257 pipeline then labelled that conditional survivor `run2l_selected_class`. This is not the independent Run2-L pick. The patch preserves `run2l.independent_selected` and emits separate fields:
- `run2l_independent_raw_selected_class`: argmax/tie-rule selection from Run2-L's complete pre-Hard-Zero 1/X/2 vector.
- `run2l_hard_zero_conditional_selected_class`: the required conditional survivor after removing the frozen Run1 class.
- Existing conditional distribution and candidate union remain diagnostic; AMD268 continues to block final Double Chance release.

This change does not alter the inherited Hard-Zero computation; it corrects reporting and makes independent-run evaluation possible.

## Verified source limitations affecting strength and draws

AMD257 currently computes lambdas from Gamma-Poisson goal-for and opponent goals-against rates, then geometrically blends them. Its own output labels opponent-strength adjustment and home-advantage coefficient unavailable. It consumes no complete event-state timelines, so draw persistence, equalizer access/conversion, lead protection, draw recovery, late equalizer hazard and score-state transitions are not numerically applied. AMD269 DNA and AMD270 draw state are currently explicitly descriptive/not applied or NOT EXECUTED.

## New independent diagnostic module

`contract58321_strength_draw_audit.py` adds:
- Strict pre-kickoff evidence validation, five-match minimum, source IDs, unique match IDs, newest-first order.
- Run1 all-venue and Run2-L home-only/away-only sample contracts.
- Separate strength dimensions (points, goal difference, scoring/conceding, opponent rating) without arbitrary hand-weighted composite.
- Explicit disagreement diagnostics without manufacturing a stronger-team selection.
- Draw results-only descriptors while event-level draw pathways remain UNKNOWN.
- A fail-closed chronological three-class calibration registry interface.

The module is diagnostics only and is not yet wired to live source enrichment or to the native probability consumer. It requires independently sourced time-valid opponent ratings and verified event data; it does not fabricate either.

## Local validation

The five new unit tests for sample isolation, draw UNKNOWN handling, and calibration fail-closed behavior passed locally after fixing the dataclass import and a venue-isolation test fixture. The full repository test suite and GitHub Actions CI remain to be run on this PR.

## Acceptance blockers — not resolved by this patch

1. Reconstruct the user's 17-fixture evaluation ledger with fixture IDs, pre-match probabilities, Run1 raw pick, Run2-L raw pick, Hard-Zero conditional pick, kickoff/capture timestamps and final scores. User recollection alone is not training data.
2. Enrich match evidence with opponent-strength ratings calculated strictly as-of each historical kickoff; then fit and chronologically validate the strength model.
3. Obtain complete event timelines/chance denominators to derive the seven draw pathways independently in both runs. Results-only scores cannot prove equalizer access or conversion.
4. Fit and chronologically validate the 1/X/2 calibration, including Brier, Log Loss, classwise reliability, confidence intervals and baseline comparisons.
5. Wire the validated features and coefficients into both Run1 and independently reacquired Run2-L native inputs, prove exact consumer bindings, and retain full provenance.
6. Run full CI, replay real historical fixtures, verify no regressions, merge and deploy.

**No calibrated accuracy improvement, full contract execution, or production release is claimed by AMD272.**


## AMD272 incremental implementation (2026-12-27)

The OpenLigaDB adapter now preserves historical opponent IDs and raw goal-event score timelines. Run1 is constrained to the latest five all-venue fixtures; Run2-L independently uses the latest five home-only / away-only fixtures.

A new as-of opponent-strength module computes each opponent's points-per-match percentile using only completed league matches strictly before the historical fixture kickoff. Fewer than five prior matches means UNKNOWN. League home-goal advantage and each team's recent results strength are also derived as separate numeric diagnostics. These values are not applied as forecast coefficients because no chronological out-of-sample coefficient artifact has yet been trained and accepted.

Where the provider goal timeline is complete and reconciles exactly to the final score, the draw audit derives team-specific equalizer events, late equalizer events, score-state transitions and lead-protection / lead-loss rates. Chance access/conversion denominators, draw time-in-state persistence and late-event hazard exposure remain UNKNOWN; they are not inferred from goals alone.

The free sync workflow now requests 2021–2026 OpenLigaDB snapshots for bl1/bl2 and attempts a non-force rebase before pushing snapshots to avoid races with concurrent source commits. Acquisition success and complete historical coverage still require workflow evidence.

**Release boundary remains unchanged:** final 1X2 and Double Chance are BLOCKED. This patch is not a calibrated model and is not deployed.

 
## Rolling-origin training and native consumer verification

All 12 OpenLigaDB season snapshots for bl1/bl2 (2021–2026) were acquired successfully. The AMD272 trainer builds independent Run1 and Run2-L feature streams and evaluates three chronological folds (2024, 2025, 2026), with train/validation/untouched-holdout periods kept separate inside each fold. Validation-only temperature and class-bias calibration is applied; paired bootstrap intervals use 2,000 replicates.

The current candidate registry contains only Bundesliga 1 because both independent runs pass the aggregate rolling-origin statistical gate there. Bundesliga 2 remains excluded because neither run passes. For bl1:
- Run1: Brier 0.6308 vs 0.6534 baseline; Log Loss 1.0485 vs 1.0778; holdout n=713; both 95% paired-bootstrap delta intervals are strictly negative.
- Run2-L: Brier 0.6285 vs 0.6549 baseline; Log Loss 1.0484 vs 1.0800; holdout n=688; both 95% paired-bootstrap delta intervals are strictly negative.

The frozen paired registry was consumed by the native pipeline for the scheduled Borussia Dortmund–Mainz fixture (2027-01-08). Both independent candidate vectors normalized to 1. The native output retained final_1x2=BLOCKED_NOT_CALIBRATED and double_chance_union=BLOCKED_NOT_CALIBRATED; candidate execution did not authorize public release.

This remains a results-only candidate, not full contract acceptance. The production candidate was trained through the 2025 season and calibrated on the 2026 validation window; there is no untouched future holdout after that window. Event chance denominators, draw time-in-state persistence/hazard exposure, and verified player/lineup/coach inputs remain UNKNOWN. The candidate applies only to bl1; no cross-league transfer is assumed.
