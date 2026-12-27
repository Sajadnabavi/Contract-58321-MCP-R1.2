"""Competition-scoped importer for the CC BY 4.0 Football Charts open dataset.

Unlike the older association-code importer, this module keeps each lower-tier
competition/group separate. The source has UTC kickoffs and goal minutes, but
not the scoring side for every goal; score-state/draw events remain UNKNOWN.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from historical_evidence_merge import merge_season_snapshot, merge_competition_report, write_json

DATA_URL = "https://zenodo.org/records/23348754/files/football_charts_matches.csv?download=1"
DATASET_PAGE = "https://www.football-charts.com/dataset"
DOI = "10.5281/zenodo.23348754"
LICENSE = "CC-BY-4.0"

# Exact country + league labels from the published dataset's 92-league index.
COMPETITION_MAP = {
    ("England", "League One"): "ENG_L1",
    ("England", "League Two"): "ENG_L2",
    ("Italy", "Serie B"): "ITA_SERIE_B",
    ("Italy", "Serie C - Group A"): "ITA_SERIE_C_GROUP_A",
    ("Italy", "Serie C - Group B"): "ITA_SERIE_C_GROUP_B",
    ("Portugal", "Liga Portugal 2"): "POR_LIGA2",
    ("Spain", "LaLiga2"): "ESP_SEGUNDA",
    ("Spain", "La Liga2"): "ESP_SEGUNDA",
    ("Spain", "LaLiga 2"): "ESP_SEGUNDA",
    ("Spain", "Segunda División"): "ESP_SEGUNDA",
    ("Spain", "Primera RFEF - Group 1"): "ESP_PRIMERA_RFEF_GROUP_1",
    ("Spain", "Primera RFEF - Group 2"): "ESP_PRIMERA_RFEF_GROUP_2",
    ("France", "Ligue 2"): "FRA_LIGUE2",
    ("France", "National"): "FRA_NATIONAL",
    ("Turkey", "1. Lig"): "TUR_1_LIG",
    ("Brazil", "Serie A Betano"): "BRA_SERIE_A",
    ("Brazil", "Serie B Superbet"): "BRA_SERIE_B",
    ("Egypt", "Premier League"): "EGY_PREMIER",
    ("Morocco", "Botola Pro"): "MAR_BOTOLA",
    ("Algeria", "Ligue 1"): "ALG_L1",
    ("Saudi Arabia", "Saudi Professional League"): "KSA_PRO",
    ("Saudi Arabia", "Division 1"): "KSA_DIV1",
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _team_key(competition_id: str, name: str) -> int:
    digest = hashlib.sha256(
        f"{competition_id}:{_slug(name)}".encode("utf-8")
    ).hexdigest()
    return int(digest[:15], 16) + 1


def _score(value: Any) -> dict[str, int] | None:
    match = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", str(value or ""))
    if not match:
        return None
    return {"home": int(match.group(1)), "away": int(match.group(2))}


def _goal_minutes(value: Any) -> list[int] | None:
    if value is None or str(value).strip() == "":
        return []
    output = []
    for token in str(value).split(","):
        try:
            minute = int(float(token.strip()))
        except (TypeError, ValueError):
            return None
        if minute < 0 or minute > 150:
            return None
        output.append(minute)
    return output


def normalize_rows(rows: list[Mapping[str, Any]], source_sha256: str) -> dict[str, dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    rejected: dict[str, int] = {}
    for index, row in enumerate(rows):
        country = str(row.get("country") or "").strip()
        league = str(row.get("league_name") or "").strip()
        competition_id = COMPETITION_MAP.get((country, league))
        if not competition_id:
            continue
        home = str(row.get("home_team") or "").strip()
        away = str(row.get("away_team") or "").strip()
        if not home or not away or _slug(home) == _slug(away):
            rejected["INVALID_TEAM_NAMES"] = rejected.get("INVALID_TEAM_NAMES", 0) + 1
            continue
        kickoff = str(row.get("kickoff_utc") or "").strip()
        try:
            parsed = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("timezone missing")
            kickoff = parsed.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            rejected["INVALID_UTC_KICKOFF"] = rejected.get("INVALID_UTC_KICKOFF", 0) + 1
            continue
        full_time = _score(row.get("ft_result"))
        half_time = _score(row.get("ht_result"))
        if full_time is None:
            rejected["INVALID_FULL_TIME_SCORE"] = rejected.get("INVALID_FULL_TIME_SCORE", 0) + 1
            continue
        season = str(row.get("season") or "").strip()
        season_match = re.match(r"(20\d{2})", season)
        if not season_match:
            rejected["INVALID_SEASON"] = rejected.get("INVALID_SEASON", 0) + 1
            continue
        minute_values = _goal_minutes(row.get("all_goal_times"))
        expected_goals = full_time["home"] + full_time["away"]
        if minute_values is None:
            minute_status = "UNKNOWN_INVALID_MINUTE_VALUE"
        elif len(minute_values) != expected_goals:
            minute_status = "UNKNOWN_MINUTE_SCORE_MISMATCH"
        else:
            minute_status = "GOAL_MINUTES_COMPLETE_SIDE_UNKNOWN"

        row_hash = hashlib.sha256(
            json.dumps(dict(row), ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        match_hash = hashlib.sha256(
            f"{competition_id}|{season}|{kickoff}|{_slug(home)}|{_slug(away)}|{full_time}".encode("utf-8")
        ).hexdigest()[:24]
        match = {
            "match_id": f"fc-open:{competition_id.lower()}:{match_hash}",
            "source_row_index": index,
            "source_row_sha256": row_hash,
            "competition_id": competition_id,
            "competition_name": league,
            "country": country,
            "provider_season": season,
            "season": int(season_match.group(1)),
            "kickoff": kickoff,
            "kickoff_precision": "UTC",
            "utc_instant_parsed": True,
            "stadium_timezone_verified": False,
            "t10_eligible": False,
            "home_team": {"id": _team_key(competition_id, home), "name": home},
            "away_team": {"id": _team_key(competition_id, away), "name": away},
            "team_identity_status": "COMPETITION_SCOPED_NAME_KEY_NOT_CANONICAL_PROVIDER_ID",
            "finished": True,
            "full_time_score": full_time,
            "half_time_score": half_time,
            "goal_minutes": minute_values,
            "goal_timeline_status": minute_status,
            "goals": [],
            "score_state_events_status": "UNKNOWN_SCORING_SIDE_NOT_IN_DATASET",
            "source_provider": "Football Charts Open Dataset",
            "source_license": LICENSE,
            "source_url": DATASET_PAGE,
            "source_doi": DOI,
            "source_sha256": source_sha256,
            "source_attribution": "Data: Football Charts (football-charts.com), CC BY 4.0",
        }
        grouped.setdefault((competition_id, season), []).append(match)

    output = {}
    for (competition_id, season), matches in grouped.items():
        by_id: dict[str, dict[str, Any]] = {}
        conflicts = set()
        for match in matches:
            prior = by_id.get(match["match_id"])
            if prior is None:
                by_id[match["match_id"]] = match
            elif prior["full_time_score"] != match["full_time_score"]:
                conflicts.add(match["match_id"])
        accepted = [row for key, row in by_id.items() if key not in conflicts]
        accepted.sort(key=lambda row: (row["kickoff"], row["match_id"]))
        output.setdefault(competition_id, {})[season] = {
            "schema": "AMD274-CCBY-COMPETITION-SEASON-1",
            "competition_id": competition_id,
            "competition_name": accepted[0]["competition_name"] if accepted else None,
            "provider_season": season,
            "season": accepted[0]["season"] if accepted else None,
            "provider": "Football Charts Open Dataset",
            "license": LICENSE,
            "doi": DOI,
            "source_url": DATASET_PAGE,
            "source_sha256": source_sha256,
            "source_row_count": len(matches),
            "duplicate_conflicts_excluded": len(conflicts),
            "match_count": len(accepted),
            "matches": accepted,
            "limitations": [
                "Fixed historical snapshot 2023-2026; no current live fixtures or T-10 capture",
                "Goal minutes have no reliable scoring-side attribution; draw score-state transitions remain UNKNOWN",
                "Team IDs are competition-scoped name keys, not provider-native or canonical identities",
                "No player, lineup, injury, coach, xG or shot data in this open dataset",
            ],
        }
    return output


def acquire(input_csv: Path | None, output_dir: Path) -> dict[str, Any]:
    if input_csv:
        handle = input_csv.open("r", encoding="utf-8-sig", newline="")
    else:
        request = urllib.request.Request(
            DATA_URL, headers={"User-Agent": "Contract58321-AMD274-CCBY/1.0"}
        )
        handle = urllib.request.urlopen(request, timeout=90)
    try:
        raw = handle.read()
    finally:
        handle.close()
    source_sha256 = hashlib.sha256(raw).hexdigest()
    import io
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    rows = list(reader)
    grouped = normalize_rows(rows, source_sha256)
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for competition_id, seasons in grouped.items():
        for season, payload in seasons.items():
            folder = output_dir / competition_id
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{season}.json"
            merged_payload = merge_season_snapshot(target, payload)
            write_json(target, merged_payload)
            summary.setdefault(competition_id, {})[season] = {
                "status": "ACQUIRED",
                "match_count": merged_payload["match_count"],
                "snapshot_match_count": payload["match_count"],
                "preserved_older_rows": merged_payload["preserved_older_rows"],
                "updated_existing_rows": merged_payload["updated_existing_rows"],
                "source_sha256": source_sha256,
                "file": str(target),
            }
    source_labels = sorted({
        (str(row.get("country") or "").strip(), str(row.get("league_name") or "").strip())
        for row in rows
        if row.get("country") and row.get("league_name")
    })
    labels_by_id: dict[str, list[dict[str, str]]] = {}
    for (country, league), competition_id in COMPETITION_MAP.items():
        labels_by_id.setdefault(competition_id, []).append({"country": country, "league": league})
    return {
        "provider": "Football Charts Open Dataset",
        "license": LICENSE,
        "doi": DOI,
        "source_url": DATA_URL,
        "source_sha256": source_sha256,
        "competition_count": len(summary),
        "season_count": sum(len(seasons) for seasons in summary.values()),
        "competitions": summary,
        "source_competition_labels": [{"country": c, "league": l} for c, l in source_labels],
        "unmapped_target_competitions": [
            {"competition_id": competition_id, "accepted_source_labels": labels}
            for competition_id, labels in sorted(labels_by_id.items())
            if competition_id not in grouped
        ],
        "policy": "CC BY 4.0 attribution retained; no coverage inferred for unmapped competitions.",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-csv", default="")
    parser.add_argument("--output-dir", default="contract58321_build/data/football_charts_global")
    parser.add_argument("--report", default="contract58321_build/data/football_charts_global_report.json")
    args = parser.parse_args()
    try:
        result = acquire(Path(args.input_csv) if args.input_csv else None, Path(args.output_dir))
    except Exception as exc:
        result = {
            "provider": "Football Charts Open Dataset",
            "license": LICENSE,
            "doi": DOI,
            "source_url": DATA_URL,
            "competition_count": 0,
            "season_count": 0,
            "competitions": {},
            "source_competition_labels": [],
            "unmapped_target_competitions": [
                {"competition_id": competition_id, "accepted_source_labels": [
                    {"country": country, "league": league}
                    for (country, league), cid in COMPETITION_MAP.items() if cid == competition_id
                ]}
                for competition_id in sorted(set(COMPETITION_MAP.values()))
            ],
            "source_errors": [{"error": str(exc), "status": "SOURCE_ERROR_RETRY_PENDING"}],
            "release_authorized": False,
        }
    report_path = Path(args.report)
    result = merge_competition_report(report_path, result)
    all_target_ids = set(COMPETITION_MAP.values())
    result["unmapped_target_competitions"] = [
        {"competition_id": competition_id, "accepted_source_labels": [
            {"country": country, "league": league}
            for (country, league), cid in COMPETITION_MAP.items() if cid == competition_id
        ]}
        for competition_id in sorted(all_target_ids - set(result.get("competitions", {})))
    ]
    write_json(report_path, result)

    print(json.dumps({
        "competition_count": result["competition_count"],
        "season_count": result["season_count"],
        "unmapped_target_competitions": result["unmapped_target_competitions"],
        "report": str(report_path),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
