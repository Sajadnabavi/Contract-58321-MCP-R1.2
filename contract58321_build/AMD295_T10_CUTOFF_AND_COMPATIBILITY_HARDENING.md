# AMD295 — T−10 cutoff integrity and legacy acquisition preservation

**Status:** additive hardening in the AMD293/294 candidate branch. Diagnostic-only; no forecast release.

## Root defect corrected

AMD283 enforced a kickoff-minus-ten-minute eligibility boundary for historical rows. AMD294 initially passed the kickoff instant itself to its API-Football and OpenLigaDB selectors. That widened the admissible history interval by ten minutes and did not preserve the earlier root cutoff contract.

AMD295 makes the cutoff explicit and consistent:

- Parse the fixture kickoff as an offset-aware timestamp and normalize it to UTC.
- Derive `evidence_cutoff_utc = kickoff_utc - 10 minutes`.
- Use that instant for all four independent API-Football history windows.
- Use the same instant for both fresh OpenLigaDB run snapshots, team-form selection and the pre-cutoff league context panel.
- Pass the explicit cutoff into AMD293's evidence brain; the brain preserves the actual kickoff separately and rejects any history row at or after the cutoff.
- Report the cutoff in the normalized fixture evidence package.

## Compatibility and preservation audit

The old AMD283 module remains present and its standalone tool/import path remains registered. The AMD294 discovery route is an enhanced acquisition route, but it is not evidence that every earlier provider fallback has been retained. Before merge, verify that source-order policy, provider failure isolation, T−10 semantics and historical reconstruction remain covered by regression tests. No prior module or public tool is removed by AMD295.

## Data integrity

- No score, event, lineup, player, injury or coach data is synthesized.
- Missing fields remain UNKNOWN.
- Run1 and Run2-L are not averaged or blended.
- Cached snapshots remain ineligible to prove independent live acquisitions.
- OpenLigaDB remains results-only; it cannot establish event-state, player, lineup or tactical facts.
- The pre-cutoff league panel is a descriptive PPM/goal-difference proxy, not a fitted Elo/SPI strength model.

## Tests added

- OpenLigaDB run selection receives the exact UTC instant ten minutes before kickoff, including offset normalization.
- AMD293 rejects a match timestamp after T−10 even when it is still before kickoff.

## Release boundary

This amendment does **not** implement exact stadium-local T−10 capture, four-engine numeric feature binding, independently fitted Run1/Run2-L coefficients, chronological rolling holdout calibration, or Double Chance authorization. It does not change the existing fail-closed release gate. Passing CI proves software checks only; it does not prove live provider coverage or predictive skill.
