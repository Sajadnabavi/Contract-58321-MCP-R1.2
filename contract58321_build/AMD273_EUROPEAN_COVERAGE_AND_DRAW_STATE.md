# AMD273 — European top-flight coverage and score-state draw modeling

## Scope

The catalogue contains all 55 UEFA member associations. The intended scope is the men's senior domestic top division. Liechtenstein is explicitly `NO_DOMESTIC_LEAGUE` and is not assigned a fabricated competition.

The source map is complete at the repository level:
- `openfootball/europe`: 47 country directories; 45 have top-flight Football.TXT seasons. Bosnia has no top-flight file in this repository; Liechtenstein's directory is cup-only.
- `openfootball/world`: Israel and Kazakhstan top-flight files.
- `openfootball/football.json`: 13 association feeds, including the six remaining established top-flight feeds not present in the Europe text repository (Austria, Belgium, England, Germany, Italy, Spain), plus overlapping leagues.
- Bosnia and Herzegovina is explicitly searched through OpenLigaDB and the Football Charts API; it is not counted as acquired until a verified top-flight result set is returned.
- Football Charts CC BY 4.0 open dataset: current historical top-flight coverage for 30 countries, used where it provides the richer result/timestamp record.
- OpenLigaDB: free results/fixtures for the native leagues that actually exist in its current catalogue.
- Football Charts no-key REST: incremental current-season personal/research acquisition, strictly capped at one league catalogue request plus 24 results requests per daily batch.

Repository-level source mapping is not the same as verified season-level coverage. Every acquisition run writes per-association and per-season status, match counts, source identity, and errors. Missing seasons remain missing; they are not synthesized.

## Canonical match and team identity

All public historical providers use a deterministic name-derived team identity and match identity based on association, season, match date, home name, and away name. Cross-source rows are merged only when those identities match exactly. Conflicting full-time scores for the same canonical match are excluded rather than arbitrarily selecting one provider.

OpenLigaDB numeric IDs are retained as a separate provider-native identity. Native IDs are preferred for live use only when the same provider supplies at least three seasons and at least 300 matches; otherwise the stable public-source history is used for model training and the live provider identity remains unverified.

## Football.TXT event reconstruction

OpenFootball Europe/World files are parsed for:
- match date, teams, full-time score, half-time score, matchday/stage, and source-local kickoff time;
- scorer side and scorer minute where the source provides them;
- cumulative score after each goal.

A goal timeline is marked `COMPLETE` only when the scorer-minute counts reconcile exactly with the full-time score and event order is unambiguous. Otherwise the event timeline remains `UNKNOWN`. Source-local kickoff times are not treated as UTC: those matches are grouped at day precision to prevent same-day result leakage, and they are never T−10 eligible.

## Numeric draw-state features

When a complete goal timeline exists, both team perspectives consume:
- draw-state time fraction;
- lead-state and trailing-state time fractions;
- distinct lead opportunities, lead losses, and lead protection by lead episode;
- trailing episodes and the fraction recovered to a draw;
- equalizer and late-equalizer counts;
- late equalizer hazard per minute of late trailing exposure;
- score-state transitions.

Matches without complete goal timelines contribute explicit coverage information and remain unknown for event-dependent fields. Shot/chance access and conversion denominators, xG, player/lineup/absence effects, and coach/bench effects are not inferred from scorer timelines and remain `UNKNOWN`.

## Release boundary

This amendment expands historical coverage and the measurable score-state draw pathway. It does not claim that all 55 leagues have equal season depth or that every league passes calibration. Run1 and Run2-L remain independent. Final 1X2 and Double Chance remain fail-closed until both runs pass chronological out-of-sample validation, provider-native live identity and T−10 evidence are verified, and the remaining chance/lineup/behavioral evidence gates are met.
