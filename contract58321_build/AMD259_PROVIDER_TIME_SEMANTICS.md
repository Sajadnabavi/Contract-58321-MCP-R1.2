# Contract 58321 — AMD259 Provider Time Semantics
Date: 2026-12-21
Base: R5.43 / AMD194–AMD258; MCP R1.2
Branch: amd258-10x-hardening-20261221
Policy: additive / zero-deletion / zero-skip / zero-fabrication / free-only

## Defect
The OpenLigaDB adapter previously copied `matchDateTimeUTC` or `matchDateTime` into one field without preserving which field was used. Downstream parsing rejected naive timestamps, silently omitting records. Treating every naive timestamp as UTC would also be unsafe when the local-time fallback is used.

## Correction
1. Prefer the explicit provider UTC field `matchDateTimeUTC`. If its ISO serialization omits an offset, normalize it as UTC because the field itself declares UTC semantics.
2. Use `matchDateTime` only as fallback. An explicit offset is accepted; a naive local value requires a resolvable IANA `timeZoneID`.
3. Unknown timezones, ambiguous DST wall times and nonexistent DST wall times remain unresolved. No local timezone or UTC offset is guessed.
4. Retain `kickoff_source_field` and `kickoff_timezone_status` on every match record.
5. Expose `datetime_issues` and aggregate `datetime_normalization_status` in the provider snapshot.
6. `team_form` consumes only normalized timezone-aware UTC kickoff values and reports unresolved finished-match timestamps instead of silently pretending they were valid.

## Regression coverage
Added tests for:
- naive explicit UTC field;
- local IANA timezone conversion;
- unknown Windows/non-IANA timezone rejection;
- ambiguous daylight-saving wall time rejection;
- end-to-end fetch → normalized timestamp → team-form consumption;
- unresolved timestamp visibility.

## Attribution and source quality
OpenLigaDB's public data is licensed under ODbL 1.0. Preserve the attribution notice in snapshots and any public output. Coverage and data quality are community-maintained and selective; OpenLigaDB states that it has no immutable historical snapshots or public change history.

## Limits
- This does not create an exact T−10 capture or a scheduled snapshot service.
- It does not authenticate OpenLigaDB publisher truth or improve coverage.
- It does not add lineups, player availability, xG, coach/tactical/event data.
- It does not establish Run1/Run2-L independence or chronological predictive improvement.
- It does not turn AMD257 results-only estimates into four-engine evidence.
- No paid source or infrastructure is introduced.

## Acceptance
The complete repository CI must pass on the final branch head, including compileall, pytest and Docker build. Merge, production deploy and real-match activation remain separate gates.

END AMD259
