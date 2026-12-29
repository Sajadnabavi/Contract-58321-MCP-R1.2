# AMD337 — independent goalkeeper numerical consumption

## Purpose
Add an explicit goalkeeper layer independent of team defence. Keeper evidence is collected separately for the home and away goalkeeper and independently in Run1 and Run2-L.

## Numerical contract
- Run1 and Run2-L require separate acquisition IDs, disjoint evidence-record IDs, distinct fingerprints and independent input objects.
- A source-backed, uncertainty-labelled opponent-goal log-rate effect is applied with the sign convention: a HOME goalkeeper modifies AWAY attack rate; an AWAY goalkeeper modifies HOME attack rate.
- Native score-rate inputs are multiplied by exp(log-rate effect), so the adjusted rates flow into the complete score distribution and full-space 1/X/2 calculation.
- Stateful Monte Carlo receives separate evidence-backed HOME_ATTACK / AWAY_ATTACK effects and exposes the consumed records in its output.
- Event/player/coach/bench Monte Carlo receives separate goalkeeper log-rate modifiers keyed to the opposing attacking team; these modifiers are applied to chance-conversion hazard without overwriting team-defence prevention metrics.
- Missing keeper data remains UNKNOWN; no zero/default is generated. UNKNOWN effects cannot be numerically consumed.
- Keeper metrics are retained independently (shots faced, goals conceded, PSxG, goals prevented, save rate, one-v-one, rebounds, claims, sweeper actions, positioning/reaction and errors).

## Evidence and calibration boundary
The effect is an explicitly supplied provisional numeric estimate with source, method, retrieval/publication timestamps, uncertainty and evidence IDs. This patch does not fit a goalkeeper coefficient from descriptive metrics, claim empirical calibration, or infer missing PSxG/shot data. A future calibrated mapping must be trained and evaluated on chronological held-out real-match data before coefficient promotion.

## Integration boundary
AMD337 wires the same independently acquired keeper profiles into all four numerical branches: native score core, scoring/conceding pathways, event/player/coach/bench runtime, and stateful tactical Monte Carlo. The public engine boundary requires both Run1 and Run2-L, checks disjoint record IDs and acquisition identities, resolves every goalkeeper source and record against the accepted evidence manifest, and requires `goalkeeper_input_bindings` fingerprints. Each engine input binding must include the goalkeeper payload when this layer is supplied.

This establishes code-path consumption and synthetic regression coverage only. It does **not** establish production Native acceptance: real goalkeeper observations, complete PSxG/event coverage, point-in-time T-10 evidence, independently executed real Run1/Run2-L packages, a chronologically validated goalkeeper coefficient mapping, and live production wiring must still be demonstrated. Until then the layer is **IMPLEMENTED / SYNTHETICALLY TESTABLE / REAL-MATCH UNVALIDATED / NOT PROMOTED**.


## AMD338 — weakness / opponent-exploitation matching
Goalkeeper quality is not treated as a uniform team-wide goal-rate scalar. A separate matchup layer now compares independently evidenced keeper dimensions with the opponent's attacking tools:
- shot-stopping weakness × opponent shots-on-target / long-range shot volume;
- cross-claim weakness × opponent cross and set-piece delivery volume;
- aerial/box-organization weakness × opponent aerial threat;
- rebound-control weakness × opponent rebound pressure;
- sweeping / one-v-one weakness × opponent one-v-one access.

Only a dimension with both keeper evidence and matching opponent-attack evidence is numerically activated. Missing either side remains uncomputed/UNKNOWN, not a zero-valued capability. The resulting matchup modifiers enter the event pathway simulation separately from team defensive prevention. Keeper errors leading to shots/goals, penalties conceded and penalty-saving ability remain distinct event hazards. Synthetic tests exercise the matching logic; coefficients remain provisional until sourced real-match data and chronological holdout calibration are completed.
