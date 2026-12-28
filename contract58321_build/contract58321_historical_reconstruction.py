"""AMD277 final-stage reconstruction from verified historical match records.

This is invoked only after configured provider acquisition has completed and the
normal current-window sample is insufficient. It never creates match records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from contract58321_openligadb import team_form


class HistoricalReconstructionError(ValueError):
    pass


def reconstruct_from_historical_snapshots(
    snapshots: list[dict[str, Any]], *, home_team_id: int, away_team_id: int,
    kickoff_utc: str,
) -> dict[str, Any]:
    """Independently rebuild R1 all-venue and R2-L venue windows from real rows."""
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None:
        raise HistoricalReconstructionError("kickoff_utc must be timezone-aware")
    if not snapshots:
        return {
            "status": "NO_HISTORICAL_RECORDS",
            "method": "verified historical match reconstruction",
            "run1": {"home": [], "away": []},
            "run2l": {"home_home": [], "away_away": []},
            "attempted_snapshots": 0,
            "consumed_match_ids": [],
        }

    by_id: dict[str, dict[str, Any]] = {}
    source_by_id: dict[str, dict[str, Any]] = {}
    conflicts: list[str] = []
    for snapshot in snapshots:
        source_url = snapshot.get("source_url")
        season = snapshot.get("season")
        for match in snapshot.get("matches", []):
            match_id = match.get("match_id")
            if match_id is None:
                continue
            key = str(match_id)
            prior = by_id.get(key)
            if prior is not None and prior != match:
                conflicts.append(key)
                continue
            by_id[key] = dict(match)
            source_by_id[key] = {"source_url": source_url, "season": season}
    if conflicts:
        raise HistoricalReconstructionError(
            "conflicting provider records for match IDs: " + ",".join(sorted(set(conflicts)))
        )

    combined = {
        "matches": list(by_id.values()),
        "source_url": "MULTI_SEASON_HISTORICAL_RECONSTRUCTION",
        "retrieved_at_utc": max(
            (x.get("retrieved_at_utc", "") for x in snapshots), default=""
        ),
    }
    home = team_form(combined, home_team_id, kickoff.isoformat())
    away = team_form(combined, away_team_id, kickoff.isoformat())

    def enrich(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        output = []
        for row in rows:
            item = dict(row)
            lineage = source_by_id.get(str(row.get("match_id")), {})
            item["source_url"] = lineage.get("source_url")
            item["source_season"] = lineage.get("season")
            item["evidence_class"] = "VERIFIED_DERIVED_FROM_REAL_MATCH"
            output.append(item)
        return output

    r1_home = enrich(home["all_recent"])
    r1_away = enrich(away["all_recent"])
    r2_home = enrich(home["home_recent"])
    r2_away = enrich(away["away_recent"])
    consumed = sorted({
        str(row["match_id"])
        for rows in (r1_home, r1_away, r2_home, r2_away)
        for row in rows if row.get("match_id") is not None
    })
    return {
        "status": "EXECUTED_HISTORICAL_RECONSTRUCTION",
        "stage": "LAST_RESORT_AFTER_PROVIDER_ACQUISITION",
        "method": "rebuild team form from deduplicated, completed, pre-kickoff provider match records",
        "source_provider": "OpenLigaDB",
        "attempted_snapshots": len(snapshots),
        "unique_match_records": len(by_id),
        "consumed_match_ids": consumed,
        "run1": {"home": r1_home, "away": r1_away},
        "run2l": {"home_home": r2_home, "away_away": r2_away},
        "independence": "Run1 and Run2-L windows independently filtered from source records; no Run1 parameters reused",
        "limitations": [
            "Only completed matches with verified final scores and kickoff before fixture are usable",
            "Lineups, player identities, event timelines and tactical events are not invented or inferred from final scores",
        ],
    }
