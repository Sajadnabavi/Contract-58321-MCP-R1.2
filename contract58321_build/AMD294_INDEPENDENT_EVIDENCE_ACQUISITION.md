# AMD294 — Independent provider acquisition and normalization

## Objective
Add an executable acquisition bridge between raw provider data and AMD293's
provenance-first feature builder. The amendment is additive and diagnostic-only.

## Independent acquisition design
With API-Football credentials, the bridge performs four distinct history calls:
- Run1 home team: last completed all-venue matches;
- Run1 away team: last completed all-venue matches;
- Run2-L home team: independently reacquired home-only matches;
- Run2-L away team: independently reacquired away-only matches.

Each has its own acquisition ID, raw fixture-list hash, evidence IDs and provider
request. Run2-L is not filtered from Run1's in-memory payload. Up to 50
candidates across season boundaries are queried to find five venue-specific matches. Only FT results are
accepted; AET/PEN are excluded, and 90-minute full-time score is preferred.

If API-Football is not configured or a window has fewer than five matches, the
adapter can make two separate OpenLigaDB season-snapshot acquisitions: one for
Run1 and one fresh acquisition for Run2-L. The two runs are filtered from their
own respective snapshots. If OpenLigaDB is offline, a provenance-checked committed
snapshot may be replayed for results resilience; that replay is explicitly marked
CACHED and cannot qualify Run1/Run2-L independence or a complete execution. OpenLigaDB is a community-maintained, results-only
fallback, not an independent event/statistics provider. When provider windows
compete, one source is selected for the five-match model window by verified
sample count (API-Football wins ties); the non-selected provider payload and
ledger are retained as alternate evidence rather than blended or discarded. If both sources are
incomplete, each window reports its actual count and uncertainty.

## Match enrichment
For each API-Football match, the adapter separately requests:
- team and opponent statistics;
- event timeline, including goals, substitutions and cards;
- lineups, substitutes, formation and coach identity;
- player-level match statistics, including minutes, role, rating, goals,
  assists, shots, passing, defensive actions, duels and cards when returned.

Goal sequence completeness is checked against the verified 90-minute score.
A mismatch or missing event endpoint leaves score-state analysis UNKNOWN.
AMD293 derives score-state exposure, goals while level/trailing, equalizers,
goals conceded while leading, lead changes, substitution counts/timing and
red-card context only from reconciled event rows.

Player rollups are team-specific and retain appearance count, starts, minutes,
rolling 7-day and 14-day match-minute exposure, goals, assists, shot accuracy,
rating samples and positions. Lineup diagnostics summarize observed formations,
coach identities and adjacent starting-XI overlap when provider data supports it.
These are descriptive observations; they do not infer fatigue, injury, tactical
intent, coach tenure or causal player impact.

## Four distinct match capabilities
The feature builder emits separate, non-composited diagnostics for:
1. Score creation: goals per match plus shots, xG and big-chance rates when present.
2. Lead protection: minutes leading, goals conceded while leading and an
   exposure-normalized concession rate from complete reconciled event timelines.
3. Match control: possession and same-match opponent differentials for shots,
   xG and key passes when both teams' source fields exist. These are overall
   match indicators; possession/territory specifically while leading remains
   UNKNOWN without state-linked tracking.
4. Draw breaking: goals while level, goals/equalizers while trailing and
   exposure-normalized state rates from verified event timelines.

No composite capability score or forecast weight is produced. Missing state
timelines keep the related diagnostics UNKNOWN; a high attack metric cannot
substitute for lead protection, control or draw-breaking evidence.

## Expanded team process metrics
The normalizer maps provider fields when present, including shots, shots on
target, xG, big chances, shots inside/outside the box, possession, pass accuracy,
key passes, passes/crosses, dribbles, duels, tackles, interceptions, blocks,
clearances, recoveries, goalkeeper saves, corners, fouls and offsides.
Per-90 and same-match opponent process differentials are derived only when the
required source fields and minutes basis exist. Missing metrics remain null and
are counted explicitly.

## Failure isolation and credentials
A missing API key does not prevent the free OpenLigaDB fallback when exact team
names, league shortcut, season and kickoff are provided. A failed provider
history request affects only that window. Failed statistics, events, lineups or
player-stat endpoints affect only that evidence class for that match; other
evidence continues. No paid-plan bypass, credential guessing or silent zero-fill
is performed. The API key is read from `API_FOOTBALL_KEY`; never commit it.

## Explicitly not claimed
- CI uses mocked HTTP responses; it does not prove live provider access or
  coverage for an arbitrary league/fixture.
- Free API quotas and season coverage may prevent full enrichment.
- A pre-cutoff OpenLigaDB league-season panel supplies a descriptive opponent-
  strength proxy (points per match and goal difference per match) when available.
  It is not a fitted Elo/SPI model and remains limited by community coverage.
- API-Football and OpenLigaDB do not guarantee xG, pressure, territory, box
  entries, fatigue, injuries or coach tenure for every competition.
- OpenLigaDB supplies results/fixtures, not event timelines or player stats.
- Exact stadium-local T−10 capture is not implemented here.
- The four prediction engines do not consume AMD293/294 outputs yet.
- No chronological rolling holdout, calibration, forecast coefficient or
  Double Chance authorization is added by this amendment.

## Acceptance
Tests cover no-key behavior, four independent provider windows, fresh separate
Run1/Run2-L OpenLigaDB snapshots, event-score reconciliation, 90-minute-only
fixture selection, player evidence normalization, statistics missingness,
provider failure isolation and API quota circuit breaking. A captured real
OpenLigaDB Bundesliga 2026 season snapshot is also passed through the full
four-window acquisition/feature pipeline for Borussia Dortmund–Mainz (future
fixture in that snapshot); this validates real results-only ingestion and
cutoff handling, not predictive accuracy or live provider connectivity.
