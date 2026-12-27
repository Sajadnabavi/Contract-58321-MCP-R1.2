"""Acquire requested African, Central-American and continental competitions from OpenFootball/world."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openfootball_europe_txt import LICENSE, parse_football_txt
from historical_evidence_merge import merge_season_snapshot, merge_competition_report, write_json

TREE_URL = "https://api.github.com/repos/openfootball/world/git/trees/master?recursive=1"
RAW_BASE = "https://raw.githubusercontent.com/openfootball/world/master"
MIN_SEASON_YEAR = 2021

CODE_TO_COMPETITION = {
    "dz1": "ALG_L1",
    "cm1": "CMR_ELITE1",
    "eg1": "EGY_PREMIER",
    "ma1": "MAR_BOTOLA",
    "ng1": "NGA_PREMIER",
    "ng2": "NGA_SECOND",
    "za1": "RSA_PREMIERSHIP",
    "cr1": "CRC_PRIMERA",
    "sa1": "KSA_PRO",
    "mx1": "MEX_LIGA_MX",
    "mx2ascenso": "MEX_LIGA_EXPANSION",
    "mx2expansion": "MEX_LIGA_EXPANSION",
    "mls": "USA_MLS",
    "cafcl": "CAF_CHAMPIONS_LEAGUE",
    "afl": "AFRICAN_FOOTBALL_LEAGUE",
    "concacafcl": "CONCACAF_CHAMPIONS_CUP",
}
COMPETITION_NAMES = {
    "ALG_L1": "Algerian Ligue Professionnelle 1",
    "CMR_ELITE1": "Cameroon Elite One",
    "EGY_PREMIER": "Egyptian Premier League",
    "MAR_BOTOLA": "Morocco Botola Pro",
    "NGA_PREMIER": "Nigeria Premier Football League",
    "NGA_SECOND": "Nigeria National League",
    "RSA_PREMIERSHIP": "South African Premiership",
    "CRC_PRIMERA": "Costa Rica Primera División",
    "KSA_PRO": "Saudi Pro League",
    "MEX_LIGA_MX": "Liga MX",
    "MEX_LIGA_EXPANSION": "Liga de Expansión MX",
    "USA_MLS": "Major League Soccer",
    "CAF_CHAMPIONS_LEAGUE": "CAF Champions League",
    "AFRICAN_FOOTBALL_LEAGUE": "African Football League",
    "CONCACAF_CHAMPIONS_CUP": "CONCACAF Champions Cup",
}


def _get_bytes(url: str, timeout: int = 45) -> bytes:
    request = urllib.request.Request(url, headers={
        "Accept": "application/json,text/plain,*/*",
        "User-Agent": "Contract58321-AMD274-OpenFootballWorld/1.0",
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


def _season_start(value: Any) -> int | None:
    match = re.match(r"(20\d{2})", str(value or ""))
    return int(match.group(1)) if match else None


def _excluded_seasons(
    dataset_report_path: Path | None,
    api_progress_path: Path | None,
    football_json_report_path: Path | None,
) -> dict[tuple[str, int], str]:
    excluded: dict[tuple[str, int], str] = {}
    reports = []
    for path in (dataset_report_path, football_json_report_path):
        if path and path.exists():
            try:
                reports.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    for report in reports:
        for competition_id, seasons in (report.get("competitions", {}) or {}).items():
            for season in seasons:
                year = _season_start(season)
                if year is not None:
                    excluded[(competition_id, year)] = report.get("provider", "existing historical source")
    if api_progress_path and api_progress_path.exists():
        try:
            progress = json.loads(api_progress_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            progress = {}
        for key, state in (progress.get("completed", {}) or {}).items():
            result_file = Path(str(state.get("file") or ""))
            if state.get("status") == "ACQUIRED" and state.get("match_count", 0) > 0 and result_file.exists():
                competition_id, _, season_text = key.partition(":")
                year = _season_start(season_text)
                if year is not None:
                    excluded[(competition_id, year)] = "FootballChartsAPI personal-use result acquisition"
    return excluded


def normalize_txt(
    content: str, path: str, competition_id: str, provider_code: str,
    season_text: str, source_url: str, source_sha256: str,
) -> dict[str, Any]:
    parsed = parse_football_txt(
        content, competition_id, season_text, source_url,
        COMPETITION_NAMES[competition_id],
    )
    for index, match in enumerate(parsed.get("matches", [])):
        original_id = str(match.get("match_id") or "")
        row_hash = hashlib.sha256(
            json.dumps(match, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        match["goal_minutes"] = [
            int(goal["matchMinute"]) for goal in match.get("goals", [])
            if isinstance(goal, dict) and str(goal.get("matchMinute", "")).isdigit()
        ]
        match.update({
            "source_match_id": original_id,
            "match_id": "openfootball-world:" + hashlib.sha256(
                f"{path}|{original_id}|{match.get('stage') or match.get('round') or ''}".encode("utf-8")
            ).hexdigest()[:24],
            "source_row_index": index,
            "source_row_sha256": row_hash,
            "competition_id": competition_id,
            "competition_name": COMPETITION_NAMES[competition_id],
            "provider_season": season_text,
            "match_date": str(match.get("kickoff") or "")[:10],
            "provider_code": provider_code,
            "team_identity_status": "COMPETITION_SCOPED_NAME_KEY_NOT_CANONICAL_PROVIDER_ID",
            "source_provider": "OpenFootballWorldTXT",
            "source_license": "Public Domain",
            "source_attribution": "OpenFootball world (public-domain football results)",
            "source_path": path,
            "source_file_sha256": source_sha256,
            "stadium_timezone_verified": False,
            "utc_instant_parsed": False,
        })
        match.pop("association_code", None)
    parsed.update({
        "schema": "AMD274-OPENFOOTBALL-WORLD-TXT-1",
        "competition_id": competition_id,
        "competition_name": COMPETITION_NAMES[competition_id],
        "provider_season": season_text,
        "source_provider": "OpenFootballWorldTXT",
        "source_license": "Public Domain",
        "source_attribution": "OpenFootball world (public-domain football results)",
        "source_path": path,
        "source_url": source_url,
        "source_file_sha256": source_sha256,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Kickoff time is day-level or unverified local clock; T-10 is not eligible.",
            "Goal events are retained only when scorer-minute data reconciles with the full-time score.",
            "Team identities are competition-scoped name keys, not provider-native IDs.",
            "No xG, shot denominators, lineups, injury, coach or bench data.",
        ],
    })
    return parsed


def acquire(
    output_dir: Path,
    dataset_report_path: Path | None = None,
    api_progress_path: Path | None = None,
    football_json_report_path: Path | None = None,
) -> dict[str, Any]:
    excluded = _excluded_seasons(dataset_report_path, api_progress_path, football_json_report_path)
    tree = json.loads(_get_bytes(TREE_URL).decode("utf-8"))
    selected = []
    for item in tree.get("tree", []):
        path = str(item.get("path") or "")
        if item.get("type") != "blob" or not path.endswith(".txt"):
            continue
        filename = path.rsplit("/", 1)[-1]
        match = re.fullmatch(r"(20\d{2}(?:-\d{2})?)_([a-z0-9]+)\.txt", filename, re.I)
        if not match:
            continue
        season_text, provider_code = match.groups()
        competition_id = CODE_TO_COMPETITION.get(provider_code.lower())
        year = _season_start(season_text)
        if competition_id is None or year is None or year < MIN_SEASON_YEAR:
            continue
        if (competition_id, year) in excluded:
            continue
        selected.append((path, season_text, provider_code.lower(), competition_id))

    output_dir.mkdir(parents=True, exist_ok=True)
    acquired: dict[str, dict[str, Any]] = {}
    source_errors = []
    for path, season_text, provider_code, competition_id in sorted(selected):
        source_url = f"{RAW_BASE}/{path}"
        try:
            raw = _get_bytes(source_url)
            content = raw.decode("utf-8-sig")
            source_sha256 = hashlib.sha256(raw).hexdigest()
            snapshot = normalize_txt(
                content, path, competition_id, provider_code,
                season_text, source_url, source_sha256,
            )
            folder = output_dir / competition_id
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{season_text}.json"
            merged_snapshot = merge_season_snapshot(target, snapshot)
            write_json(target, merged_snapshot)
            acquired.setdefault(competition_id, {})[season_text] = {
                "status": "ACQUIRED",
                "match_count": merged_snapshot["match_count"],
                "snapshot_match_count": snapshot["match_count"],
                "preserved_older_rows": merged_snapshot["preserved_older_rows"],
                "updated_existing_rows": merged_snapshot["updated_existing_rows"],
                "completed_count": snapshot["completed_count"],
                "goal_timeline_complete_count": snapshot["goal_timeline_complete_count"],
                "source_file_sha256": source_sha256,
                "source_path": path,
                "file": str(target),
            }
        except Exception as exc:
            source_errors.append({
                "path": path, "competition_id": competition_id, "error": str(exc)
            })

    return {
        "provider": "OpenFootball world",
        "repository": "https://github.com/openfootball/world",
        "license": "Public Domain",
        "competition_count": len(acquired),
        "season_count": sum(len(seasons) for seasons in acquired.values()),
        "competitions": acquired,
        "source_errors": source_errors,
        "skipped_due_to_other_source": [
            {"competition_id": cid, "season_start_year": year, "preferred_source": provider}
            for (cid, year), provider in sorted(excluded.items())
            if cid in set(CODE_TO_COMPETITION.values())
        ],
        "covered_by_other_sources": sorted({
            cid for cid, _ in excluded if cid in set(CODE_TO_COMPETITION.values())
        }),
        "target_competition_ids": sorted(set(CODE_TO_COMPETITION.values())),
        "unmapped_target_competition_ids": sorted(
            set(CODE_TO_COMPETITION.values()) - set(acquired) -
            {cid for cid, _ in excluded if cid in set(CODE_TO_COMPETITION.values())}
        ),
        "release_authorized": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="contract58321_build/data/openfootball_world")
    parser.add_argument("--report", default="contract58321_build/data/openfootball_world_report.json")
    parser.add_argument("--dataset-report", default="contract58321_build/data/football_charts_global_report.json")
    parser.add_argument("--api-progress", default="contract58321_build/data/amd274_global_progress.json")
    parser.add_argument("--football-json-report", default="contract58321_build/data/openfootball_global_report.json")
    args = parser.parse_args()
    try:
        result = acquire(
            Path(args.output_dir),
            Path(args.dataset_report) if args.dataset_report else None,
            Path(args.api_progress) if args.api_progress else None,
            Path(args.football_json_report) if args.football_json_report else None,
        )
    except Exception as exc:
        result = {
            "provider": "OpenFootball world",
            "repository": "https://github.com/openfootball/world",
            "license": "Public Domain",
            "competition_count": 0,
            "season_count": 0,
            "competitions": {},
            "source_errors": [{"error": str(exc), "status": "SOURCE_ERROR_RETRY_PENDING"}],
            "target_competition_ids": sorted(set(CODE_TO_COMPETITION.values())),
            "unmapped_target_competition_ids": sorted(set(CODE_TO_COMPETITION.values())),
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
