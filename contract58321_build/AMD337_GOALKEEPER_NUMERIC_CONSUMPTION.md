# AMD337 — independent goalkeeper numerical consumption

## Purpose
Add an explicit goalkeeper layer independent of team defence. Keeper evidence is collected separately for the home and away goalkeeper and independently in Run1 and Run2-L.

## Numerical contract
- Run1 and Run2-L require separate acquisition IDs, disjoint evidence-record IDs, distinct fingerprints and independent input objects.
- A source-backed, uncertainty-labelled opponent-goal log-rate effect is applied with the sign convention: a HOME goalkeeper modifies AWAY attack rate; an AWAY goalkeeper modifies HOME attack rate.
- Native score-rate inputs are multiplied by exp(log-rate effect), so the adjusted rates flow into the complete score distribution and full-space 1/X/2 calculation.
- Stateful Monte Carlo receives separate evidence-backed HOME_ATTACK / AWAY_ATTACK effects and exposes the consumed records in its output.
- Missing keeper data remains UNKNOWN; no zero/default is generated. UNKNOWN effects cannot be numerically consumed.
- Keeper metrics are retained independently (shots faced, goals conceded, PSxG, goals prevented, save rate, one-v-one, rebounds, claims, sweeper actions, positioning/reaction and errors).

## Evidence and calibration boundary
The effect is an explicitly supplied provisional numeric estimate with source, method, retrieval/publication timestamps, uncertainty and evidence IDs. This patch does not fit a goalkeeper coefficient from descriptive metrics, claim empirical calibration, or infer missing PSxG/shot data. A future calibrated mapping must be trained and evaluated on chronological held-out real-match data before coefficient promotion.

## Integration boundary
AMD337 currently wires the goalkeeper effect into the native score-rate engine and stateful tactical Monte Carlo. The scoring/conceding pathway engine and event/player/coach/bench runtime are not yet wired. Consequently this is **PARTIAL / NOT NATIVE-ACCEPTED** until those remaining consumers, manifest binding, real-match evidence and independent Run1/Run2-L execution are completed and validated.
