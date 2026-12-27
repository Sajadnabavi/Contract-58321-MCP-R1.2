"""Import requested competitions from the public-domain OpenFootball football.json repository."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from historical_evidence_merge import merge_season_snapshot, merge_competition_report, write_json

TREE_URL = "https://api.github.com/repos/openfootball/football.json/git/trees/master?recursive=1"
RAW_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"
LICENSE = "Public Domain"

# Exact repository file codes mapped to canonical Contract 58321 competition IDs.
FILE_COMPETITIONS = {
    "en.3.json": "ENG_L1",
    "en.4.json": "ENG_L2",
    "it.2.json": "ITA_SERIE_B",
    "es.2.json": "ESP_SEGUNDA",
    "fr.2.json": "FRA_LIGUE2",
    "tr.2.json": "TUR_1_LIG",
    "ar.1.json": "ARG_PRIMERA",
    "br.1.json": "BRA_SERIE_A",
    "br.2.json": "BRA_SERIE_B",
    "co.1.json": "COL_PRIMERA_A",
    "mx.1.json": "MEX_LIGA_MX",
    "mls.json": "USA_MLS",
    "eg.1.json": "EGY_PREMIER",
    "dz.1.json": "ALG_L1",
    "ma.1.json": "MAR_BOTOLA",
    "uefa.cl.json": "UEFA_CHAMPIONS_LEAGUE",
    "copa.l.json": "CONMEBOL_LIBERTADORES",
    "at.cup.json": "AUT_DOMESTIC_CUP_FAMILY",
    "de.cup.json": "GER_DOMESTIC_CUP_FAMILY",
}
COMPETITION_NAMES = {
    "ENG_L1": "English League One",
    "ENG_L2": "English League Two",
    "ITA_SERIE_B": "Italy Serie B",
    "ESP_SEGUNDA": "Spanish Segunda División",
    "FRA_LIGUE2": "France Ligue 2",
    "TUR_1_LIG": "Türkiye TFF 1. Lig",
    "ARG_PRIMERA": "Argentine Primera División",
    "BRA_SERIE_A": "Campeonato Brasileiro Série A",
    "BRA_SERIE_B": "Campeonato Brasileiro Série B",
    "COL_PRIMERA_A": "Colombian Primera A",
    "MEX_LIGA_MX": "Liga MX",
    "USA_MLS": "Major League Soccer",
    "EGY_PREMIER": "Egyptian Premier League",
    "ALG_L1": "Algerian Ligue Professionnelle 1",
    "MAR_BOTOLA": "Morocco Botola Pro",
    "UEFA_CHAMPIONS_LEAGUE": "UEFA Champions League",
    "CONMEBOL_LIBERTADORES": "CONMEBOL Libertadores",
    "AUT_DOMESTIC_CUP_FAMILY": "Austrian domestic cup competitions",
    "GER_DOMESTIC_CUP_FAMILY": "German domestic cup competitions",
}


def _get_bytes(url: str, timeout: int = 45) -> bytes:
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "Contract58321-AMD274-OpenFootball/1.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP_{response.status}:{url}")
            return response.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP_{exc.code}:{url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"NETWORK:{exc.reason}:{url}") from exc


def _slug(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").casefold()).strip("-")


def _team_id(competition_id: str, name: str) -> int:
    digest = hashlib.sha256(
        f"{competition_id}:{_slug(name)}".encode("utf-8")
    ).hexdigest()
    return int(digest[:15], 16) + 1


def _score(value: Any) -> dict[str, int] | None:
    if isinstance(value, Mapping):
        try:
            home, away = int(value.get("home")), int(value.get("away"))
            return {"home": home, "away": away} if min(home, away) >= 0 else None
        except (TypeError, ValueError):
            return None
    if isinstance(value, list) and len(value) == 2:
        try:
            home, away = int(value[0]), int(value[1])
            return {"home": home, "away": away} if min(home, away) >= 0 else None
        except (TypeError, ValueError):
            return None
    return None


def normalize_file(
    payload: Mapping[str, Any], path: str, competition_id: str,
    provider_season: str, source_url: str, file_sha256: str,
) -> dict[str, Any]:
    season_match = re.match(r"(20\d{2})", provider_season)
    if not season_match:
        raise ValueError(f"invalid provider season: {provider_season}")
    season_year = int(season_match.group(1))
    matches = []
    rejected = {"invalid_date": 0, "invalid_teams": 0, "invalid_score": 0}
    source_rows = payload.get("matches", [])
    for index, row in enumerate(source_rows if isinstance(source_rows, list) else []):
        date_text = str(row.get("date") or "").strip()
        try:
            date_value = datetime.strptime(date_text, "%Y-%m-%d").date()
        except ValueError:
            rejected["invalid_date"] += 1
            continue
        home = str(row.get("team1") or row.get("home_team") or "").strip()
        away = str(row.get("team2") or row.get("away_team") or "").strip()
        if not home or not away or _slug(home) == _slug(away):
            rejected["invalid_teams"] += 1
            continue
        score_payload = row.get("score") or {}
        full_time = _score(score_payload.get("ft") if isinstance(score_payload, Mapping) else None)
        half_time = _score(score_payload.get("ht") if isinstance(score_payload, Mapping) else None)
        if full_time is None and isinstance(score_payload, list):
            full_time = _score(score_payload)
        finished = full_time is not None
        if not finished:
            rejected["invalid_score"] += 1
        row_sha = hashlib.sha256(
            json.dumps(dict(row), ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        stage = row.get("round") or row.get("matchday") or ""
        match_seed = f"{path}|{date_text}|{_slug(home)}|{_slug(away)}|{stage}"
        match_hash = hashlib.sha256(match_seed.encode("utf-8")).hexdigest()[:24]
        matches.append({
            "match_id": f"openfootball:{competition_id.lower()}:{match_hash}",
            "source_row_index": index,
            "source_row_sha256": row_sha,
            "competition_id": competition_id,
            "competition_name": COMPETITION_NAMES[competition_id],
            "provider_season": provider_season,
            "season": season_year,
            "match_date": date_value.isoformat(),
            "kickoff": f"{date_value.isoformat()}T00:00:00Z",
            "kickoff_precision": "DATE_ONLY",
            "timezone_verified": False,
            "stadium_timezone_verified": False,
            "t10_eligible": False,
            "home_team": {"id": _team_id(competition_id, home), "name": home},
            "away_team": {"id": _team_id(competition_id, away), "name": away},
            "team_identity_status": "COMPETITION_SCOPED_NAME_KEY_NOT_CANONICAL_PROVIDER_ID",
            "finished": finished,
            "full_time_score": full_time,
            "half_time_score": half_time,
            "goals": [],
            "goal_minutes": [],
            "goal_timeline_status": "UNKNOWN_NO_GOAL_MINUTES",
            "score_state_events_status": "UNKNOWN_NO_GOAL_SIDE_OR_MINUTE_DATA",
            "stage": row.get("round") or row.get("matchday"),
            "source_provider": "OpenFootballJSON",
            "source_license": LICENSE,
            "source_attribution": "OpenFootball football.json (public-domain dataset)",
            "source_url": source_url,
            "source_path": path,
            "source_file_sha256": file_sha256,
        })
    return {
        "schema": "AMD274-OPENFOOTBALL-COMPETITION-SEASON-1",
        "competition_id": competition_id,
        "competition_name": COMPETITION_NAMES[competition_id],
        "provider_season": provider_season,
        "season": season_year,
        "source_provider": "OpenFootballJSON",
        "source_license": LICENSE,
        "source_attribution": "OpenFootball football.json (public-domain dataset)",
        "source_url": source_url,
        "source_path": path,
        "source_file_sha256": file_sha256,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_row_count": len(source_rows) if isinstance(source_rows, list) else None,
        "match_count": len(matches),
        "finished_count": sum(1 for match in matches if match["finished"]),
        "rejected_rows": rejected,
        "matches": matches,
        "limitations": [
            "Kickoff is date-only; no stadium timezone or T-10 eligibility.",
            "No goal minutes or scoring-side events; draw behavior remains UNKNOWN.",
            "Team identities are competition-scoped name keys, not provider-native IDs.",
            "No player, lineup, injury, coach, tactical, xG or shot data.",
        ],
    }


def _season_start(value: Any) -> int | None:
    match = re.match(r"(20\d{2})", str(value or ""))
    return int(match.group(1)) if match else None


def acquire(
    output_dir: Path,
    dataset_report_path: Path | None = None,
    api_progress_path: Path | None = None,
) -> dict[str, Any]:
    dataset_report = (
        json.loads(dataset_report_path.read_text(encoding="utf-8"))
        if dataset_report_path and dataset_report_path.exists() else {}
    )
    api_progress = (
        json.loads(api_progress_path.read_text(encoding="utf-8"))
        if api_progress_path and api_progress_path.exists() else {}
    )
    excluded: dict[tuple[str, int], str] = {}
    for competition_id, seasons in (dataset_report.get("competitions", {}) or {}).items():
        for season in seasons:
            year = _season_start(season)
            if year is not None:
                excluded[(competition_id, year)] = "Football Charts CC BY 4.0 open dataset"
    for key, state in (api_progress.get("completed", {}) or {}).items():
        result_file = Path(str(state.get("file") or ""))
        if (
            state.get("status") == "ACQUIRED"
            and state.get("match_count", 0) > 0
            and result_file.exists()
        ):
            competition_id, _, season_text = key.partition(":")
            year = _season_start(season_text)
            if year is not None:
                excluded[(competition_id, year)] = "FootballChartsAPI personal-use result acquisition"
    tree_payload = json.loads(_get_bytes(TREE_URL).decode("utf-8"))
    paths = [
        item["path"] for item in tree_payload.get("tree", [])
        if item.get("type") == "blob"
        and item.get("path", "").count("/") == 1
        and item["path"].split("/")[-1] in FILE_COMPETITIONS
        and re.match(r"^20\d{2}(?:-\d{2})?/", item["path"])
    ]
    paths = sorted(set(paths))
    output_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, dict[str, Any]] = {}
    source_labels = []
    source_errors = []
    skipped_due_to_other_source = []
    for path in paths:
        provider_season, filename = path.split("/", 1)
        competition_id = FILE_COMPETITIONS[filename]
        start_year = _season_start(provider_season)
        if start_year is not None and (competition_id, start_year) in excluded:
            skipped_due_to_other_source.append({
                "path": path,
                "competition_id": competition_id,
                "provider_season": provider_season,
                "preferred_source": excluded[(competition_id, start_year)],
            })
            continue
        url = f"{RAW_BASE}/{path}"
        try:
            raw = _get_bytes(url)
            file_sha = hashlib.sha256(raw).hexdigest()
            payload = json.loads(raw.decode("utf-8"))
            snapshot = normalize_file(payload, path, competition_id, provider_season, url, file_sha)
            folder = output_dir / competition_id
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{provider_season}.json"
            merged_snapshot = merge_season_snapshot(target, snapshot)
            write_json(target, merged_snapshot)
            report.setdefault(competition_id, {})[provider_season] = {
                "status": "ACQUIRED",
                "match_count": merged_snapshot["match_count"],
                "snapshot_match_count": snapshot["match_count"],
                "preserved_older_rows": merged_snapshot["preserved_older_rows"],
                "updated_existing_rows": merged_snapshot["updated_existing_rows"],
                "finished_count": snapshot["finished_count"],
                "source_file_sha256": file_sha,
                "source_path": path,
                "file": str(target),
            }
            source_labels.append({"path": path, "competition_id": competition_id})
        except Exception as exc:
            source_errors.append({"path": path, "competition_id": competition_id, "error": str(exc)})
    return {
        "provider": "OpenFootball football.json",
        "repository": "https://github.com/openfootball/football.json",
        "license": LICENSE,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "competition_count": len(report),
        "season_count": sum(len(seasons) for seasons in report.values()),
        "competitions": report,
        "acquired_paths": source_labels,
        "source_errors": source_errors,
        "skipped_due_to_other_source": skipped_due_to_other_source,
        "target_competition_ids": sorted(set(FILE_COMPETITIONS.values())),
        "covered_by_other_sources": sorted({row["competition_id"] for row in skipped_due_to_other_source}),
        "unmapped_target_competition_ids": sorted(
            set(FILE_COMPETITIONS.values()) - set(report) -
            {row["competition_id"] for row in skipped_due_to_other_source}
        ),
        "release_authorized": False,
        "policy": "Public-domain historical results only; no prediction release from date-only identities.",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="contract58321_build/data/openfootball_global")
    parser.add_argument("--report", default="contract58321_build/data/openfootball_global_report.json")
    parser.add_argument("--dataset-report", default="contract58321_build/data/football_charts_global_report.json")
    parser.add_argument("--api-progress", default="contract58321_build/data/amd274_global_progress.json")
    args = parser.parse_args()
    try:
        result = acquire(
            Path(args.output_dir),
            Path(args.dataset_report) if args.dataset_report else None,
            Path(args.api_progress) if args.api_progress else None,
        )
    except Exception as exc:
        result = {
            "provider": "OpenFootball football.json",
            "repository": "https://github.com/openfootball/football.json",
            "license": LICENSE,
            "competition_count": 0,
            "season_count": 0,
            "competitions": {},
            "acquired_paths": [],
            "target_competition_ids": sorted(set(FILE_COMPETITIONS.values())),
            "covered_by_other_sources": [],
            "unmapped_target_competition_ids": sorted(set(FILE_COMPETITIONS.values())),
            "source_errors": [{"error": str(exc), "status": "SOURCE_ERROR_RETRY_PENDING"}],
            "release_authorized": False,
        }
    report_path = Path(args.report)
    result = merge_competition_report(report_path, result)
    write_json(report_path, result)
    print(json.dumps({
        "competition_count": result["competition_count"],
        "season_count": result["season_count"],
        "unmapped_target_competition_ids": result["unmapped_target_competition_ids"],
        "report": str(report_path),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
