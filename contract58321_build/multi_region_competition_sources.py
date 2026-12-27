"""AMD274 global discovery and bounded historical acquisition.

Provider candidates are exact-name AND exact-country matches. A missing country,
ambiguous identity, missing kickoff, or unverified provider term is never promoted.
Synthetic IDs are competition-scoped internal keys, not provider/canonical IDs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

BASE = "https://api.football-charts.com/api/v1"
API_KEY = os.getenv("FOOTBALL_CHARTS_API_KEY")
DAILY_LIMIT = 100 if API_KEY else 25
PER_MINUTE_LIMIT = 60 if API_KEY else 20
USER_AGENT = "Contract58321-AMD274-GlobalCompetitions/1.1"
COUNTRY_NAMES = {
    "Türkiye": ["Turkey", "Türkiye"],
    "United States": ["USA", "United States", "United States of America"],
    "United Arab Emirates": ["UAE", "United Arab Emirates"],
    "Iran": ["Iran", "IR Iran"],
}

# Preserve requested lower-tier coverage before optional global discovery.
# The free API budget is tight, so alphabetical ordering is unsafe.
PRIORITY_COMPETITION_IDS = (
    "ENG_L1", "ENG_L2", "ITA_SERIE_B", "ITA_SERIE_C_GROUP_A",
    "ITA_SERIE_C_GROUP_B", "POR_LIGA2", "ESP_SEGUNDA",
    "ESP_PRIMERA_RFEF_GROUP_1", "ESP_PRIMERA_RFEF_GROUP_2",
    "FRA_LIGUE2", "FRA_NATIONAL", "TUR_1_LIG",
    "BRA_SERIE_A", "BRA_SERIE_B", "BRA_SERIE_C", "USA_MLS",
)
PRIORITY_RANK = {competition_id: index for index, competition_id in enumerate(PRIORITY_COMPETITION_IDS)}


def _queue_sort_key(row: tuple[str, Mapping[str, Any], str, str]) -> tuple[int, int, str, str]:
    competition_id, _candidate, season_text, _key = row
    return (
        PRIORITY_RANK.get(competition_id, len(PRIORITY_RANK)),
        -(_season_year(season_text) or 0),
        competition_id,
        season_text,
    )


def _get(url: str) -> Any:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP_{response.status}:{url}")
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP_{exc.code}:{url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"NETWORK:{exc.reason}:{url}") from exc


def _slug(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def _country_aliases(country: str) -> set[str]:
    return {_slug(value) for value in COUNTRY_NAMES.get(country, [country])}


def _score(value: Any) -> dict[str, int] | None:
    if isinstance(value, dict):
        home = value.get("home", value.get("team1"))
        away = value.get("away", value.get("team2"))
        try:
            result = {"home": int(home), "away": int(away)}
            return result if min(result.values()) >= 0 else None
        except (TypeError, ValueError):
            return None
    match = re.fullmatch(r"\s*(\d+)\s*[:\-]\s*(\d+)\s*", str(value or ""))
    return {"home": int(match.group(1)), "away": int(match.group(2))} if match else None


def _season_year(value: Any) -> int | None:
    match = re.search(r"(20\d{2})", str(value or ""))
    return int(match.group(1)) if match else None


def discover(catalog: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
    available = payload.get("leagues", []) if isinstance(payload, dict) else []
    results: dict[str, Any] = {}
    for competition in catalog.get("competitions", []):
        aliases = {_slug(value) for value in competition.get("provider_aliases", []) if _slug(value)}
        country_aliases = _country_aliases(str(competition.get("region") or ""))
        grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
        for item in available:
            name = _slug(item.get("name"))
            country = _slug(item.get("country"))
            if not name or name not in aliases or not country or country not in country_aliases:
                continue
            provider_id = item.get("league")
            key = (str(provider_id), name, country)
            candidate = grouped.setdefault(key, {
                "league": provider_id,
                "name": item.get("name"),
                "country": item.get("country"),
                "type": item.get("type"),
                "seasons": [],
                "url": item.get("url"),
            })
            for season in item.get("seasons") or []:
                if season not in candidate["seasons"]:
                    candidate["seasons"].append(season)
        candidates = list(grouped.values())
        results[competition["competition_id"]] = {
            "status": (
                "UNIQUE_CANDIDATE" if len(candidates) == 1
                else "AMBIGUOUS_CANDIDATES" if candidates
                else "NO_PROVIDER_MATCH"
            ),
            "candidates": candidates,
        }
    return {
        "provider": "FootballChartsAPI",
        "catalogue_count": len(available),
        "competitions": results,
        "daily_no_key_request_limit": DAILY_LIMIT,
        "policy": "Exact provider league name and country required; discovery is not verified coverage.",
    }


def _normalize(
    payload: Mapping[str, Any],
    competition: Mapping[str, Any],
    entry: Mapping[str, Any],
    season: str,
) -> dict[str, Any]:
    competition_id = str(competition["competition_id"])
    year = _season_year(season)
    if year is None:
        raise ValueError(f"unrecognized season value: {season!r}")
    rows = []
    rejected = {"missing_team": 0, "missing_score": 0, "missing_or_invalid_kickoff": 0}
    source_rows = payload.get("matches", [])
    for item in source_rows if isinstance(source_rows, list) else []:
        home = str(item.get("homeTeam") or item.get("home_team") or "").strip()
        away = str(item.get("awayTeam") or item.get("away_team") or "").strip()
        if not home or not away or _slug(home) == _slug(away):
            rejected["missing_team"] += 1
            continue
        full_time = _score(item.get("score") or item.get("full_time_score"))
        if full_time is None:
            rejected["missing_score"] += 1
            continue
        # Date plus a local clock is not UTC evidence. Only accept an explicit
        # provider UTC instant; do not append Z to an unqualified local time.
        kickoff = str(item.get("kickoff_utc") or "").strip()
        if not kickoff:
            rejected["missing_or_invalid_kickoff"] += 1
            continue
        try:
            parsed = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("timezone missing")
            kickoff = parsed.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            rejected["missing_or_invalid_kickoff"] += 1
            continue

        def internal_team_key(name: str) -> int:
            raw = f"{competition_id}:{_slug(name)}".encode("utf-8")
            return int(hashlib.sha256(raw).hexdigest()[:15], 16) + 1

        provider_match_id = item.get("match_id") or item.get("id")
        identity_material = (
            f"{competition_id}|{year}|{provider_match_id or ''}|{kickoff}|"
            f"{_slug(home)}|{_slug(away)}"
        )
        match_hash = hashlib.sha256(identity_material.encode("utf-8")).hexdigest()[:24]
        rows.append({
            "match_id": f"amd274:{competition_id.lower()}:{year}:{match_hash}",
            "source_match_id": str(provider_match_id) if provider_match_id is not None else None,
            "competition_id": competition_id,
            "competition_name": competition.get("name"),
            "competition_type": competition.get("competition_type"),
            "kickoff": kickoff,
            "kickoff_precision": "PROVIDER_REPORTED_UTC",
            "utc_instant_parsed": True,
            "stadium_timezone_verified": False,
            "t10_eligible": False,
            "league": entry.get("name"),
            "provider_league_id": entry.get("league"),
            "season": year,
            "provider_season": str(season),
            "home_team": {"id": internal_team_key(home), "name": home},
            "away_team": {"id": internal_team_key(away), "name": away},
            "team_identity_status": "NAME_DERIVED_COMPETITION_SCOPED_INTERNAL_KEY_NOT_CANONICAL",
            "finished": True,
            "full_time_score": full_time,
            "half_time_score": _score(item.get("ht_result")),
            "goals": [],
            "first_goal_minute": item.get("first_goal_time"),
            "goal_minutes": item.get("goal_minutes") if isinstance(item.get("goal_minutes"), list) else None,
            "goal_timeline_status": (
                "COMPLETE_PROVIDER_MINUTES" if isinstance(item.get("goal_minutes"), list)
                else "PARTIAL_FIRST_GOAL_ONLY" if item.get("first_goal_time") is not None
                else "UNKNOWN_NOT_PROVIDED"
            ),
            "stage": item.get("stage"),
            "source_provider": "FootballChartsAPI",
            "source_license": "PERSONAL_RESEARCH_USE_ATTRIBUTION_REQUIRED_NO_RAW_DATA_REDISTRIBUTION",
            "source_attribution": payload.get("attribution") or "Data by football-charts.com",
            "source_url": payload.get("source_url") or entry.get("url"),
        })
    return {
        "schema": "AMD274-COMPETITION-MATCHES-1",
        "competition_id": competition_id,
        "competition_name": competition.get("name"),
        "season": year,
        "provider_season": str(season),
        "source_provider": "FootballChartsAPI",
        "source_url": payload.get("source_url") or entry.get("url"),
        "api_request_url": f"{BASE}/leagues/{entry.get('league')}/results/?season={season}",
        "source_attribution": payload.get("attribution") or "Data by football-charts.com",
        "source_terms_status": "PERSONAL_RESEARCH_ONLY_ATTRIBUTION_REQUIRED_NO_RAW_DATA_REDISTRIBUTION",
        "source_match_rows": len(source_rows) if isinstance(source_rows, list) else None,
        "match_count": len(rows),
        "rejected_rows": rejected,
        "matches": rows,
    }


def acquire_batch(
    catalog_path: Path, data_dir: Path, progress_path: Path, budget: int = 24
) -> dict[str, Any]:
    if budget < 0:
        raise ValueError("budget cannot be negative")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    progress = (
        json.loads(progress_path.read_text(encoding="utf-8"))
        if progress_path.exists() else {"completed": {}, "daily_usage": {}}
    )
    today = datetime.now(timezone.utc).date().isoformat()
    usage = progress.setdefault("daily_usage", {})
    used_today = int(usage.get(today, 0))
    remaining_today = max(0, DAILY_LIMIT - used_today)
    if remaining_today < 1:
        return {
            "status": "DAILY_PROVIDER_LIMIT_REACHED",
            "attempted": [],
            "completed_count": len(progress.setdefault("completed", {})),
            "pending_count": None,
        }

    # Count the catalogue request against the persistent daily quota.
    payload = _get(f"{BASE}/leagues/")
    usage[today] = used_today + 1
    discovery = discover(catalog, payload)
    completed = progress.setdefault("completed", {})
    by_id = {row["competition_id"]: row for row in catalog["competitions"]}
    queue = []
    for competition_id, result in discovery["competitions"].items():
        if result["status"] != "UNIQUE_CANDIDATE":
            continue
        candidate = result["candidates"][0]
        if candidate.get("league") is None:
            continue
        seasons = set()
        for value in candidate.get("seasons", []):
            season_value = value.get("season") if isinstance(value, dict) else value
            season_text = str(season_value)
            if _season_year(season_text) is not None:
                seasons.add(season_text)
        for season_text in sorted(seasons, key=lambda value: (_season_year(value) or 0, value), reverse=True):
            key = f"{competition_id}:{season_text}"
            previous = completed.get(key, {})
            previous_file = Path(str(previous.get("file") or ""))
            if (
                previous.get("status") == "ACQUIRED"
                and previous.get("match_count", 0) > 0
                and previous_file.exists()
            ):
                continue
            queue.append((competition_id, candidate, season_text, key))
    queue.sort(key=_queue_sort_key)

    result_budget = min(DAILY_LIMIT - 1, budget, max(0, remaining_today - 1))
    attempted = []
    stop_reason = None
    target_root = data_dir / "multi_region_competitions"
    for competition_id, candidate, season, key in queue[:result_budget]:
        rate_limited = False
        url = f"{BASE}/leagues/{candidate['league']}/results/?season={season}"
        try:
            snapshot = _normalize(_get(url), by_id[competition_id], candidate, season)
            folder = target_root / competition_id
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{season}.json"
            target.write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            state = {
                "status": "ACQUIRED" if snapshot["match_count"] else "ACQUIRED_EMPTY_REQUIRES_REVIEW",
                "match_count": snapshot["match_count"],
                "source_match_rows": snapshot["source_match_rows"],
                "rejected_rows": snapshot["rejected_rows"],
                "file": str(target),
            }
            completed[key] = state
            attempted.append({"competition_id": competition_id, "season": season, **state})
        except Exception as exc:
            # Failed requests remain retryable and are never mistaken for completion.
            completed[key] = {"status": "ACQUISITION_ERROR_RETRY_PENDING", "error": str(exc)}
            attempted.append({
                "competition_id": competition_id, "season": season,
                "status": "ERROR", "error": str(exc),
            })
            rate_limited = "HTTP_429" in str(exc) or "RATE_LIMIT" in str(exc).upper()
        usage[today] = int(usage.get(today, 0)) + 1
        time.sleep(60 / PER_MINUTE_LIMIT + 0.1)
        if rate_limited:
            stop_reason = "PROVIDER_RATE_LIMITED_RETRY_PENDING"
            break

    progress.update({
        "completed": completed,
        "daily_usage": usage,
        "discovery": discovery,
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "daily_limit": DAILY_LIMIT,
        "stop_reason": stop_reason,
        "per_minute_limit": PER_MINUTE_LIMIT,
        "authentication_mode": "FREE_API_KEY" if API_KEY else "NO_KEY",
        "daily_requests_used_today": usage[today],
        "max_result_requests_per_run": 24,
    })
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    progress_path.write_text(
        json.dumps(progress, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    pending = sum(
        1 for competition_id, result in discovery["competitions"].items()
        if result["status"] == "UNIQUE_CANDIDATE"
        for value in result["candidates"][0].get("seasons", [])
        if (
            lambda season_text: _season_year(season_text) is not None and
            completed.get(f"{competition_id}:{season_text}", {}).get("status") != "ACQUIRED"
        )(str(value.get("season") if isinstance(value, dict) else value))
    )
    return {
        "status": stop_reason or "ACQUISITION_BATCH_EXECUTED",
        "stop_reason": stop_reason,
        "discovery": discovery,
        "attempted": attempted,
        "completed_count": len(completed),
        "pending_count": pending,
        "daily_requests_used_today": usage[today],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", default="contract58321_build/data/amd274_source_registry.json")
    parser.add_argument("--data-dir", default="contract58321_build/data")
    parser.add_argument("--progress", default="contract58321_build/data/amd274_global_progress.json")
    parser.add_argument("--budget", type=int, default=24)
    args = parser.parse_args()
    catalog_path = Path(args.catalog)
    progress_path = Path(args.progress)
    try:
        if not catalog_path.exists():
            from build_multi_region_registry import build_source_registry
            catalog_path.parent.mkdir(parents=True, exist_ok=True)
            catalog_path.write_text(json.dumps(build_source_registry(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result = acquire_batch(catalog_path, Path(args.data_dir), progress_path, args.budget)
    except Exception as exc:
        progress_path.parent.mkdir(parents=True, exist_ok=True)
        progress = (
            json.loads(progress_path.read_text(encoding="utf-8"))
            if progress_path.exists() else {"completed": {}, "daily_usage": {}}
        )
        progress.update({
            "discovery_status": "SOURCE_ERROR_RETRY_PENDING",
            "source_error": str(exc),
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "authentication_mode": "FREE_API_KEY" if API_KEY else "NO_KEY",
            "daily_limit": DAILY_LIMIT,
        })
        progress_path.write_text(json.dumps(progress, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result = {
            "status": "SOURCE_ERROR_RETRY_PENDING",
            "attempted": [],
            "completed_count": len(progress.get("completed", {})),
            "pending_count": None,
        }
    print(json.dumps({
        "status": result["status"],
        "attempted": result.get("attempted", []),
        "completed_count": result.get("completed_count", 0),
        "pending_count": result.get("pending_count"),
        "daily_requests_used_today": result.get("daily_requests_used_today"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
