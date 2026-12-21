# Contract 58321 — AMD262 Free Historical Event, Lineup and Coach Data
Date: 2026-12-21
Base: R5.43 / AMD194–AMD261; MCP R1.2
Policy: additive / zero-deletion / zero-skip / zero-fabrication / free-only

## Source added
StatsBomb Open Data (Hudl), public repository:
https://github.com/hudl/open-data

The repository publishes selected historical competition/season match records, event JSON, lineup JSON and selected 360 data. The match records can include team/manager identity, match date, local kickoff string, stadium, referee and final score. Event and lineup files provide player actions, shot xG, formations, starting XI, position intervals, cards and substitution/role changes.

## Implemented adapter
Added `contract58321_statsbomb_open_data.py` with:
- competition catalogue retrieval;
- selected competition/season match list retrieval;
- exact home/away/date historical fixture resolution;
- match-specific event and lineup retrieval only (no full repository download);
- event-derived team features: shots, xG, goals, passes, completed passes, crosses, pressures, interceptions, clearances, recoveries, duels and cards;
- player-level event counts and xG;
- historical formation events and player-role shape from StatsBomb tactics records;
- red-card/dismissal-aware player-minute integrity checks, including post-dismissal position conflicts;
- lineup-derived starter identity, position intervals, substitute timing and minutes when the source provides enough information;
- manager identity and match metadata;
- source URLs, response-completion retrieval timestamps, payload SHA-256 hashes and attribution.

## Critical eligibility boundary
This is historical research data, not a live feed:
- It cannot confirm current or probable lineups for a future fixture.
- Its kickoff field is not timezone-qualified and cannot establish T−10.
- It cannot supply current injury/availability status.
- Coverage is selective by competition and season.
- Missing matches/fields remain UNKNOWN; absence is never converted to zero.
- Historical lineups and events can support retrospective feature research, role analysis and chronological backtesting only when the exact data cutoff is respected.

## Terms and attribution
The StatsBomb Open Data README asks users to cite StatsBomb and use its logo when publishing research based on the data. The repository's license metadata is not a standard SPDX identifier. Do not describe the data as unrestricted or relicense raw files. Retain the required attribution and review current StatsBomb terms before external redistribution or publication.

## Regression and live smoke tests
Added tests for:
- exact historical fixture resolution and ambiguity rejection;
- team/player event feature extraction;
- shot xG and goal accounting;
- lineup starter and minutes derivation;
- manager identity retention;
- strict position interval clock parsing;
- match-specific retrieval without downloading the full repository.
- GitHub Actions live smoke test fetches one public Bundesliga historical match (match 3895292) from the real StatsBomb raw source and validates events, lineups, player features and all three source hashes.

## Latest CI verification
On branch head `0796a22296442a06d66e2705d74e2a83f90ab794` (2026-12-21):
- 152 tests passed;
- Python compileall passed;
- live StatsBomb historical-source smoke passed for match 3895292, including event/lineup extraction, tactical shape events and three payload SHA-256 values;
- Docker image build passed;
- push and pull-request workflow runs both completed successfully.

## Non-claims
- No real-time or T−10 activation is claimed.
- No current injury or availability ingestion is claimed.
- No learned tactical coefficient is introduced.
- No predictive improvement is claimed.
- No paid API or infrastructure is introduced.

END AMD262
