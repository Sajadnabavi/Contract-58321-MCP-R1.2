"""AMD293/294 provider-to-feature acquisition bridge.

Performs four separate API-Football history acquisitions (Run1 all-venue and
Run2-L venue-specific), enriches selected historical fixtures with statistics,
events and lineups, normalizes source payloads for the evidence brain, and
preserves provider-level lineage. Requires API_FOOTBALL_KEY; it never invents
or silently substitutes unavailable observations.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from typing import Any, Mapping

import httpx

from contract58321_evidence_brain import build_evidence_brain, WINDOWS


class AcquisitionError(ValueError):
    pass


def _hash(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _utc(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise AcquisitionError("kickoff_utc must be timezone-aware ISO-8601") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise AcquisitionError("kickoff_utc must include timezone")
    return dt.astimezone(timezone.utc)


def _get(client: httpx.Client, base: str, key: str, endpoint: str,
         params: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    response = client.get(
        base.rstrip("/") + "/" + endpoint.lstrip("/"),
        headers={"x-apisports-key": key},
        params=dict(params),
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise AcquisitionError(f"INVALID_JSON:{endpoint}") from exc
    if not isinstance(payload, dict) or payload.get("errors"):
        raise AcquisitionError(f"PROVIDER_ERROR:{endpoint}")
    if not isinstance(payload.get("response"), list):
        raise AcquisitionError(f"INVALID_RESPONSE_SHAPE:{endpoint}")
    return payload, sha256(response.content).hexdigest()


def _fixture_identity(item: Mapping[str, Any]) -> tuple[str, str, str, str, str, int, int] | None:
    fixture = item.get("fixture") or {}
    teams = item.get("teams") or {}
    goals = item.get("goals") or {}
    home, away = teams.get("home") or {}, teams.get("away") or {}
    status = (fixture.get("status") or {}).get("short")
    if status not in {"FT", "AET", "PEN"}:
        return None
    if not fixture.get("id") or not fixture.get("date") or not home.get("id") or not away.get("id"):
        return None
    hg, ag = goals.get("home"), goals.get("away")
    if not isinstance(hg, int) or not isinstance(ag, int):
        return None
    return (str(fixture["id"]), str(fixture["date"]), str(home["id"]),
            str(away["id"]), status, hg, ag)


def _team_stats(payload: Mapping[str, Any], team_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    response = payload.get("response") or []
    by_id: dict[str, dict[str, Any]] = {}
    aliases = {
        "Total Shots": "shots", "Shots on Goal": "shots_on_target",
        "Ball Possession": "possession_pct", "Passes %": "pass_accuracy_pct",
        "Duels %": "duel_win_pct", "Corners": "corners", "Fouls": "fouls",
        "Offsides": "offsides", "Total Tackles": "tackles",
        "Interceptions": "interceptions", "Blocked Shots": "blocks",
        "Clearances": "clearances",
    }
    for side in response:
        tid = str((side.get("team") or {}).get("id"))
        stats: dict[str, Any] = {}
        for stat in side.get("statistics") or []:
            name, value = stat.get("type"), stat.get("value")
            key = aliases.get(name)
            if not key or value is None:
                continue
            if isinstance(value, str) and value.endswith("%"):
                value = value[:-1]
            try:
                stats[key] = float(value)
                if stats[key].is_integer() and key not in {"possession_pct", "pass_accuracy_pct", "duel_win_pct"}:
                    stats[key] = int(stats[key])
            except (TypeError, ValueError):
                continue
        by_id[tid] = stats
    own = by_id.get(str(team_id), {})
    opponent = next((v for k, v in by_id.items() if k != str(team_id)), {})
    return own, opponent


def _event_timeline(payload: Mapping[str, Any], home_id: int, away_id: int,
                    final_home: int, final_away: int) -> tuple[list[dict[str, Any]], bool]:
    raw = payload.get("response") or []
    ordered = sorted(raw, key=lambda e: (
        int((e.get("time") or {}).get("elapsed") or 0),
        int((e.get("time") or {}).get("extra") or 0),
    ))
    score = {str(home_id): 0, str(away_id): 0}
    out: list[dict[str, Any]] = []
    goals_seen = 0
    for event in ordered:
        team = event.get("team") or {}
        tid = str(team.get("id"))
        detail = str((event.get("detail") or "")).lower()
        kind = str(event.get("type") or "").lower()
        is_goal = kind == "goal" or "goal" in detail
        if is_goal and tid in score:
            score[tid] += 1
            goals_seen += 1
        tm = event.get("time") or {}
        minute = int(tm.get("elapsed") or 0) + (int(tm.get("extra") or 0) / 1000)
        out.append({
            "minute": minute, "type": "goal" if is_goal else kind,
            "team_id": tid, "detail": detail,
            "score_home": score[str(home_id)], "score_away": score[str(away_id)],
        })
    complete = goals_seen == final_home + final_away and (
        score[str(home_id)] == final_home and score[str(away_id)] == final_away
    )
    return out, complete


def _lineup_snapshot(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    result = []
    for side in payload.get("response") or []:
        team = side.get("team") or {}
        coach = side.get("coach") or {}
        result.append({
            "team_id": team.get("id"), "team_name": team.get("name"),
            "formation": side.get("formation"),
            "coach": {"id": coach.get("id"), "name": coach.get("name")},
            "startXI": side.get("startXI") or [],
            "substitutes": side.get("substitutes") or [],
        })
    return result


def _acquire_window(client: httpx.Client, *, key: str, base: str, team_id: int,
                    cutoff: datetime, venue_filter: str | None,
                    window_name: str, season: int | None,
                    max_candidates: int = 20) -> dict[str, Any]:
    # Separate calls are made for every window, including repeated team IDs in Run1/Run2-L.
    params: dict[str, Any] = {
        "team": team_id, "last": max_candidates,
        "to": cutoff.date().isoformat(),
    }
    if season is not None:
        params["season"] = season
    payload, digest = _get(client, base, key, "fixtures", params)
    records = []
    for item in payload["response"]:
        ident = _fixture_identity(item)
        if ident is None:
            continue
        match_id, date, home_id, away_id, status, hg, ag = ident
        match_time = _utc(date)
        if match_time >= cutoff:
            continue
        if str(team_id) not in {home_id, away_id}:
            continue
        venue = "home" if home_id == str(team_id) else "away"
        if venue_filter and venue != venue_filter:
            continue
        records.append({
            "match_id": match_id, "match_utc": match_time.isoformat(),
            "home_id": int(home_id), "away_id": int(away_id),
            "venue": venue, "goals_home": hg, "goals_away": ag,
            "goals_for": hg if venue == "home" else ag,
            "goals_against": ag if venue == "home" else hg,
            "status": status, "fixture_payload": item,
        })
    records.sort(key=lambda x: x["match_utc"], reverse=True)
    records = records[:5]
    acquisition_id = _hash({
        "window": window_name, "team": team_id, "cutoff": cutoff.isoformat(),
        "retrieved_payload": digest,
    })
    ledger = [{
        "source_id": f"api-football:{window_name}:team:{team_id}",
        "provider": "API-Football", "endpoint": "fixtures",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "payload_sha256": digest, "request_parameters": params,
        "evidence_record_id": f"{acquisition_id}:fixture-list",
    }]
    normalized = []
    for row in records:
        fid = int(row["match_id"])
        stats_payload, stats_hash = _get(client, base, key, "fixtures/statistics", {"fixture": fid})
        events_payload, events_hash = _get(client, base, key, "fixtures/events", {"fixture": fid})
        lineup_payload, lineup_hash = _get(client, base, key, "fixtures/lineups", {"fixture": fid})
        own_stats, opp_stats = _team_stats(stats_payload, team_id)
        events, events_complete = _event_timeline(
            events_payload, row["home_id"], row["away_id"],
            row["goals_home"], row["goals_away"],
        )
        match_source_id = f"api-football:fixture:{fid}"
        evidence_id = f"{acquisition_id}:fixture:{fid}"
        ledger.extend([
            {"source_id": f"{match_source_id}:statistics", "provider": "API-Football",
             "endpoint": "fixtures/statistics", "payload_sha256": stats_hash,
             "evidence_record_id": f"{evidence_id}:statistics"},
            {"source_id": f"{match_source_id}:events", "provider": "API-Football",
             "endpoint": "fixtures/events", "payload_sha256": events_hash,
             "evidence_record_id": f"{evidence_id}:events"},
            {"source_id": f"{match_source_id}:lineups", "provider": "API-Football",
             "endpoint": "fixtures/lineups", "payload_sha256": lineup_hash,
             "evidence_record_id": f"{evidence_id}:lineups"},
        ])
        normalized.append({
            "match_id": str(fid), "match_utc": row["match_utc"],
            "team_id": str(team_id),
            "opponent_id": str(row["away_id"] if row["venue"] == "home" else row["home_id"]),
            "venue": row["venue"], "team_is_home": row["venue"] == "home",
            "source_id": match_source_id, "evidence_record_id": evidence_id,
            "goals_for": row["goals_for"], "goals_against": row["goals_against"],
            "minutes": 90, "team_stats": own_stats, "opponent_stats": opp_stats,
            "events": events, "events_complete": events_complete,
            "lineups": lineups, "detail_status": detail_status,
            "event_source_hash": events_hash, "statistics_source_hash": stats_hash,
            "lineup_source_hash": lineup_hash,
            "raw_fixture_hash": _hash(row["fixture_payload"]),
        })
    return {
        "window": window_name, "team_id": team_id,
        "venue_filter": venue_filter, "acquisition_id": acquisition_id,
        "requested_candidate_count": max_candidates,
        "sample_count": len(normalized), "target_count": 5,
        "sample_target_met": len(normalized) == 5,
        "status": "ACQUIRED" if len(normalized) == 5 else
                  "PARTIAL_LOW_SAMPLE" if normalized else "UNKNOWN_NO_VERIFIED_MATCHES",
        "matches": normalized, "source_ledger": ledger,
        "fixture_list_payload_sha256": digest,
    }


def acquire_professional_evidence(*, fixture: Mapping[str, Any],
                                  season: int | None = None,
                                  timeout_seconds: float = 20.0) -> dict[str, Any]:
    """Acquire four independent recent-match windows and build AMD293 features."""
    if not isinstance(fixture, Mapping):
        raise AcquisitionError("fixture must be a mapping")
    kickoff = _utc(fixture.get("kickoff_utc"))
    home_id, away_id = fixture.get("home_team_id"), fixture.get("away_team_id")
    if not isinstance(home_id, int) or not isinstance(away_id, int) or home_id <= 0 or away_id <= 0 or home_id == away_id:
        raise AcquisitionError("positive distinct numeric home_team_id and away_team_id are required")
    if not 1 <= timeout_seconds <= 60:
        raise AcquisitionError("timeout_seconds must be between 1 and 60")
    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        return {
            "contract": "58321", "amendment": "AMD294",
            "status": "NOT_CONNECTED_KEY_REQUIRED",
            "required_secret": "API_FOOTBALL_KEY",
            "windows": {name: {"status": "UNKNOWN_NO_PROVIDER_CREDENTIAL", "matches": []} for name in WINDOWS},
            "feature_build": "NOT_EXECUTED",
            "release_eligible": False,
        }
    base = os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io")
    start = datetime.now(timezone.utc).isoformat()
    acquired: dict[str, Any] = {}
    # Four separate provider acquisitions; Run2-L is not filtered from Run1's in-memory payload.
    with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
        acquired["run1_home_all_venue"] = _acquire_window(
            client, key=api_key, base=base, team_id=home_id, cutoff=kickoff,
            venue_filter=None, window_name="run1_home_all_venue", season=season)
        acquired["run1_away_all_venue"] = _acquire_window(
            client, key=api_key, base=base, team_id=away_id, cutoff=kickoff,
            venue_filter=None, window_name="run1_away_all_venue", season=season)
        acquired["run2l_home_home"] = _acquire_window(
            client, key=api_key, base=base, team_id=home_id, cutoff=kickoff,
            venue_filter="home", window_name="run2l_home_home", season=season)
        acquired["run2l_away_away"] = _acquire_window(
            client, key=api_key, base=base, team_id=away_id, cutoff=kickoff,
            venue_filter="away", window_name="run2l_away_away", season=season)
    windows = {key: value["matches"] for key, value in acquired.items()}
    normalized_fixture = {
        "fixture_id": str(fixture.get("fixture_id") or f"{home_id}-{away_id}-{kickoff.isoformat()}"),
        "kickoff_utc": kickoff.isoformat(),
        "home_team_id": str(home_id), "away_team_id": str(away_id),
    }
    # League table is intentionally not fabricated from team-only queries.
    features = build_evidence_brain(fixture=normalized_fixture, windows=windows, league_rows=[])
    ledgers = {key: value["source_ledger"] for key, value in acquired.items()}
    return {
        "contract": "58321", "amendment": "AMD294",
        "module": "FOUR_WINDOW_INDEPENDENT_PROVIDER_ACQUISITION",
        "status": "EXECUTED" if all(v["sample_target_met"] for v in acquired.values()) else "EXECUTED_PARTIAL",
        "started_at_utc": start, "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "fixture": normalized_fixture,
        "windows": acquired,
        "source_ledger": [entry for rows in ledgers.values() for entry in rows],
        "features": features,
        "run_independence": {
            "status": "FOUR_SEPARATE_PROVIDER_HISTORY_REQUESTS_EXECUTED",
            "acquisition_ids": {key: value["acquisition_id"] for key, value in acquired.items()},
            "run1_run2l_overlap_allowed": True,
            "run2l_not_derived_from_run1": True,
        },
        "coverage": {
            "historical_results": "ACQUIRED_PER_WINDOW",
            "match_statistics": "ACQUIRED_WHEN_PROVIDER_RETURNS",
            "event_timelines": "ACQUIRED; completeness verified by goal-score reconciliation",
            "lineups_and_bench": "ACQUIRED_WHEN_PROVIDER_RETURNS",
            "xg_big_chances_pressing_box_entries": "UNKNOWN_IF_NOT_IN_PROVIDER_RESPONSE",
            "player_minutes_fatigue_and_injuries": "NOT_DERIVED_FROM_TEAM_TOTALS",
            "coach_tenure_and_tactical_regime": "UNKNOWN_REQUIRES_DATED_COACH_HISTORY",
            "league_strength_and_opponent_quality": "NOT_COMPUTED_NO_FULL_PREMATCH_LEAGUE_PANEL",
            "stadium_local_t10": "NOT_CAPTURED",
        },
        "consumer_contract": {
            "raw_to_normalized_features": "EXECUTED",
            "four_engine_numeric_consumption": "NOT_EXECUTED",
            "chronological_calibration": "NOT_EXECUTED",
            "prediction_release": "BLOCKED_PENDING_CONSUMER_AND_CALIBRATION",
        },
        "provider_policy": "API_FOOTBALL_KEY_REQUIRED; free-plan quotas are not bypassed; provider errors and missing fields remain explicit.",
        "release_eligible": False,
    }
