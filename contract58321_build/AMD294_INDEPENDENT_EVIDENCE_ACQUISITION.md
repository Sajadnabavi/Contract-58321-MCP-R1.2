# AMD294 — Independent provider acquisition and normalization

## Scope
AMD294 adds an executable API-Football acquisition bridge to the AMD293 evidence
brain. It is not a forecast release and does not change calibrated coefficients.

## Four independent history acquisitions
For each fixture, the bridge performs four distinct provider history requests:
- Run1 home team, last completed all-venue matches;
- Run1 away team, last completed all-venue matches;
- Run2-L home team, independently reacquired home-only matches;
- Run2-L away team, independently reacquired away-only matches.

Each request has a distinct acquisition ID, payload hash, source ID and evidence
record lineage. Run2-L is not produced by filtering the in-memory Run1 rows.
The provider is queried for up to 20 candidate fixtures to find five venue-
specific completed matches. Only completed FT fixtures are included; AET/PEN
matches are excluded so extra time and shootout scores cannot leak into a
90-minute model.

## Enrichment and normalization
For each selected match, the bridge separately requests:
- team and opponent match statistics;
- event timeline, with goal sequence and score progression reconstructed from
  source events and completeness checked against the verified 90-minute score;
- starting XI, substitutes, formation and coach identity where provider returns
  them.

It normalizes supported metrics (shots, shots on target, possession, pass
accuracy, duels, tackles, interceptions, blocks, clearances, corners, fouls,
offsides) into the AMD293 input schema. Unavailable metrics remain absent/null.
Lineup payloads are preserved as player-level evidence; this amendment does not
invent player minutes, injuries, fatigue, roles, tactical intent or coach tenure.

## Resilience
A missing API key returns four explicit UNKNOWN windows. A failed fixture-history
request affects only that window. Failed statistics, events or lineup endpoints
affect only that evidence class for that match; other acquired evidence continues.
No paid-plan bypass, credential guessing, or silent zero-fill is performed.

## Input
The adapter requires numeric provider home/away team IDs and a timezone-aware
UTC kickoff. The optional season parameter constrains the provider query.
The API-Football key is read only from the `API_FOOTBALL_KEY` environment
variable; do not paste it into source code or commit it.

## Current limitations and release gates
- API-Football credentials and actual provider coverage are required for live
  execution; CI uses mocked HTTP responses only.
- API-Football free-plan quotas/coverage may prevent five windows or enrichment.
- The provider response does not itself establish coach tenure, tactical regime,
  xG, big chances, pressure, box entries, fatigue or a full league opponent-
  strength panel. These remain UNKNOWN until separately sourced.
- Exact stadium-local T−10 snapshot capture is not implemented here.
- Four-engine numeric binding, chronological rolling holdout calibration,
  player-impact modelling, strength reconciliation and prediction release are
  not implemented by AMD294.

## Acceptance
AMD294 tests cover no-key behavior, four distinct acquisition windows, source
event score reconciliation, statistics normalization and missing-field
preservation. Synthetic tests validate adapter logic only; they do not prove
live provider coverage or predictive validity.
