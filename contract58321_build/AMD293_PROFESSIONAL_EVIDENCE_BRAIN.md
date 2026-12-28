# AMD293 — Provenance-first professional football evidence brain

## Objective
Add an additive analysis layer between raw provider observations and downstream
forecast engines. The purpose is to improve evidence acquisition quality,
normalization, feature derivation, match-state interpretation and auditability.
This amendment does not remove or silently replace any earlier AMD requirement.

## Implemented in this amendment
- Four distinct evidence windows are retained: Run1 home all-venue, Run1 away
  all-venue, Run2-L home team's home-only sample, and Run2-L away team's
  away-only sample.
- Every match row requires match identity, timezone-aware timestamp, team and
  opponent identity, verified score, provider source ID and evidence-record ID.
- Kickoff cutoff is enforced; post-kickoff rows are rejected.
- Duplicate match IDs, invalid score values, malformed numeric metrics and
  venue contamination in Run2-L are rejected.
- Per-90 process indicators are derived for shots, shots on target, big chances,
  box entries, touches in box, key passes, crosses, progressive passes, pressure,
  high turnovers, defensive actions, set pieces, counterattacks and discipline
  when supplied by the provider.
- Possession, pass accuracy, duels and shot-accuracy/possession-adjusted rates
  are retained only when source fields exist. Missing metrics remain null and
  have explicit missingness counts.
- Recency-weighted descriptive summaries use a disclosed 45-day half-life.
- Opponent context is derived from pre-cutoff league results only, as points
  per match and goal difference per match. This is a transparent proxy, not a
  fitted Elo/SPI strength rating or a causal adjustment.
- When a complete source-backed event timeline exists, score-state exposure,
  goals while level/trailing, equalizers, goals conceded while leading and lead
  changes are derived with an event hash. Without events, score-state metrics
  remain UNKNOWN.
- Raw evidence hashes, source IDs, evidence-record IDs, window hashes and an
  aggregate input hash are emitted.

## Explicit non-inference rules
This layer does not invent xG, player roles, fatigue, injuries, lineup certainty,
coach tenure, formation, tactical intent, pressure, or event chains. It does not
infer a coach's intent from substitutions. It does not turn a descriptive metric
into a scoring coefficient. It does not claim that separately supplied Run1
and Run2-L payloads were independently acquired; upstream acquisition manifests
must prove that.

## Release boundary
`build_evidence_brain` is diagnostic-only. It does not execute or bind
four engines, does not calibrate 1/X/2, does not unlock Double Chance and is not
forecast-release eligible. Coefficients and cross-engine fusion remain blocked
until real historical data pass chronological rolling-origin validation,
untouched holdout evaluation, calibration and sensitivity/ablation gates.
Synthetic unit tests prove deterministic validation/derivation behavior only.

## Acceptance tests
The AMD293 tests cover four-window preservation, UNKNOWN behavior, cutoff leakage,
duplicate IDs, Run2-L venue constraints, missing-stat nulls, opponent-strength
cutoff, event-score validation and score-state equalizer derivation.
