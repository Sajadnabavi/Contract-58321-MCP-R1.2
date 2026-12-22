# AMD258 historical engine status

This branch is additive and is not deployed to Render.

## Intended model
- Two-year lookback is a maximum context window, not a requirement for direct head-to-head matches.
- Opponent strength is reconstructed chronologically from results available before each historical match.
- Team attacking and conceding rates are adjusted in opposite directions for opponent strength.
- Recent matches receive higher weight through a declared 180-day half-life.
- Player-vs-player co-presence and minute overlap are emitted only when both lineups are present; player performance is not inferred from co-presence.
- Unknown evidence remains UNKNOWN.

## Runtime and archive
- AMD257 OpenLigaDB prediction path now invokes AMD258 and passes its indices into Run1 and Run2-L goal-rate construction.
- Up to three league-season snapshots are considered, subject to provider coverage.
- Set CONTRACT58321_HISTORY_DB to a filesystem path backed by persistent storage to enable append-only SQLite archive reads/writes.
- A configured path does not prove durability. The deployment must verify that the path is on a persistent volume and that data survives restart/redeploy.
- If the variable is absent, only the fetched snapshots for the current run are analyzed; no persistent archive is claimed.

## Not complete
- Player/coach/event feeds are not yet bound into the four-engine execute_integrated_engines input manifest.
- Full four-engine numeric consumption, exact stadium-local T-10 capture, calibrated player effects and production persistent storage are not yet verified.
- This branch must pass CI and be reviewed before deployment.
