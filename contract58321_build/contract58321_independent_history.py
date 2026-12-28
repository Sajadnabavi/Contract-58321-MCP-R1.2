"""AMD283: independently reacquire recent match windows from API-Football.

This module supplies verified scoreline evidence only. Run1 and Run2-L use
four separate provider requests; Run2-L is not sliced from Run1's response.
No tactical, player, xG, draw-behaviour or four-engine parameters are inferred.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

BASE = "https://v3.football.api-sports.io"
FINISHED_REGULATION = {"FT"}


class HistoryAcquisitionError(RuntimeError):
    """Provider response or identity could not be trusted."""


def _utc(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("kickoff_utc must be an ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("kickoff_utc must include a timezone offset")
    return dt.astimezone(timezone.utc)


def _fetch(client: httpx.Client, key: str, team_id: int, last: int,
           timezone_name: str, acquisition_id: str, window: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    params = {"team": team_id, "last": last, "timezone": timezone_name}
    url = BASE + "/fixtures?" + urlencode(params)
    response = client.get(BASE + "/fixtures", headers={"x-apisports-key": key}, params=params)
    retrieved = datetime.now(timezone.utc).isoformat()
    if response.status_code in (401, 403):
        raise HistoryAcquisitionError("API_FOOTBALL_AUTH_OR_PLAN_RESTRICTED")
    if response.status_code == 429:
        raise HistoryAcquisitionError("API_FOOTBALL_RATE_LIMITED")
    if response.status_code != 200:
        raise HistoryAcquisitionError(f"API_FOOTBALL_HTTP_{response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise HistoryAcquisitionError("API_FOOTBALL_INVALID_JSON") from exc
    if not isinstance(payload, dict) or payload.get("errors") or not isinstance(payload.get("response"), list):
        raise HistoryAcquisitionError("API_FOOTBALL_INVALID_RESPONSE_SHAPE")
    digest = hashlib.sha256(response.content).hexdigest()
    source_id = f"api-football:{acquisition_id}:{window}:{team_id}"
    ledger = {
        "source_id": source_id, "provider": "API-Football", "url": str(response.request.url),
        "retrieved_at_utc": retrieved, "http_status": 200, "payload_sha256": digest,
        "request_parameters": params, "acquisition_id": acquisition_id,
        "window": window, "team_id": team_id,
    }
    return payload["response"], ledger


def _normalize(rows: list[dict[str, Any]], *, team_id: int, kickoff: datetime,
               cutoff: datetime, source_id: str, venue_filter: str | None) -> list[dict[str, Any]]:
    result = []
    for item in rows:
        fixture = item.get("fixture") or {}
        teams = item.get("teams") or {}
        goals = item.get("goals") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        if home.get("id") == team_id:
            venue, gf, ga, opponent = "home", goals.get("home"), goals.get("away"), away.get("name")
        elif away.get("id") == team_id:
            venue, gf, ga, opponent = "away", goals.get("away"), goals.get("home"), home.get("name")
        else:
            continue
        stamp = fixture.get("date")
        try:
            played = _utc(stamp)
        except (ValueError, TypeError):
            continue
        if played >= cutoff or played >= kickoff:
            continue
        if (fixture.get("status") or {}).get("short") not in FINISHED_REGULATION:
            continue
        if not isinstance(goals.get("home"), int) or not isinstance(goals.get("away"), int):
            continue
        if venue_filter and venue != venue_filter:
            continue
        match_id = fixture.get("id")
        if not isinstance(match_id, int):
            continue
        result_code = "W" if gf > ga else "D" if gf == ga else "L"
        result.append({
            "match_id": str(match_id), "match_utc": played.isoformat(),
            "team_id": team_id, "venue": venue, "opponent": opponent,
            "goals_for": gf, "goals_against": ga, "result": result_code,
            "finished": True, "status": "REAL_PROVIDER_DATA",
            "source_id": source_id,
        })
    result.sort(key=lambda row: row["match_utc"], reverse=True)
    unique = {}
    for row in result:
        unique.setdefault(row["match_id"], row)
    return list(unique.values())[:5]


def acquire_independent_recent_windows(
    *, home_team_id: int, away_team_id: int, kickoff_utc: str,
    timezone_name: str = "Europe/Amsterdam", timeout_seconds: float = 15.0,
    api_key: str | None = None, client: httpx.Client | None = None,
    last: int = 50,
) -> dict[str, Any]:
    """Acquire Run1 all-venue and independently reacquired Run2-L venue windows."""
    if not all(isinstance(x, int) and x > 0 for x in (home_team_id, away_team_id)):
        raise ValueError("team IDs must be positive integers")
    if home_team_id == away_team_id:
        raise ValueError("home and away team IDs must differ")
    if not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60")
    if not 5 <= last <= 100:
        raise ValueError("last must be between 5 and 100")
    kickoff = _utc(kickoff_utc)
    cutoff = kickoff.replace()  # T-10 eligibility boundary for each historical record.
    from datetime import timedelta
    cutoff = cutoff - timedelta(minutes=10)
    key = (api_key if api_key is not None else os.getenv("API_FOOTBALL_KEY", "")).strip()
    if not key:
        return {
            "status": "UNKNOWN_PROVIDER_CREDENTIAL_MISSING",
            "required_secret": "API_FOOTBALL_KEY", "windows": {},
            "four_engine_execution": "NOT_EXECUTED",
        }
    owned = client is None
    http = client or httpx.Client(timeout=timeout_seconds, follow_redirects=False)
    acquisition_ids = {name: str(uuid.uuid4()) for name in ("RUN1_HOME", "RUN1_AWAY", "RUN2L_HOME", "RUN2L_AWAY")}
    requests = [
        ("RUN1_HOME", home_team_id, None, "run1_home_all_venue"),
        ("RUN1_AWAY", away_team_id, None, "run1_away_all_venue"),
        ("RUN2L_HOME", home_team_id, "home", "run2l_home_home"),
        ("RUN2L_AWAY", away_team_id, "away", "run2l_away_away"),
    ]
    windows, ledger, failures = {}, [], []
    try:
        for acquisition_key, team_id, venue, window_key in requests:
            acquisition_id = acquisition_ids[acquisition_key]
            try:
                raw, source = _fetch(http, key, team_id, last, timezone_name, acquisition_id, window_key)
                ledger.append(source)
                rows = _normalize(raw, team_id=team_id, kickoff=kickoff, cutoff=cutoff,
                                  source_id=source["source_id"], venue_filter=venue)
                windows[window_key] = {
                    "status": "VERIFIED_DERIVED" if rows else "UNKNOWN_NO_ELIGIBLE_FINISHED_MATCHES",
                    "target": 5, "count": len(rows), "sample_quality": "TARGET_MET" if len(rows) == 5 else
                    "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY" if rows else "UNKNOWN",
                    "matches": rows,
                    "acquisition_id": acquisition_id,
                    "source_id": source["source_id"],
                }
            except (httpx.HTTPError, HistoryAcquisitionError) as exc:
                failures.append({"window": window_key, "status": "UNAVAILABLE", "reason": str(exc)})
                windows[window_key] = {
                    "status": "UNKNOWN_PROVIDER_UNAVAILABLE", "target": 5, "count": 0,
                    "sample_quality": "UNKNOWN", "matches": [], "acquisition_id": acquisition_id,
                }
    finally:
        if owned:
            http.close()
    r1_ids = {windows.get(k, {}).get("acquisition_id") for k in ("run1_home_all_venue", "run1_away_all_venue")}
    r2_ids = {windows.get(k, {}).get("acquisition_id") for k in ("run2l_home_home", "run2l_away_away")}
    independence = len(r1_ids | r2_ids) == 4 and not (r1_ids & r2_ids)
    counts = {k: v.get("count", 0) for k, v in windows.items()}
    all_nonempty = all(counts.get(k, 0) > 0 for k in (
        "run1_home_all_venue", "run1_away_all_venue", "run2l_home_home", "run2l_away_away"))
    target_met = all(counts.get(k, 0) >= 5 for k in (
        "run1_home_all_venue", "run1_away_all_venue", "run2l_home_home", "run2l_away_away"))
    return {
        "contract": "58321", "module": "AMD283_INDEPENDENT_RECENT_HISTORY",
        "status": "EXECUTED_TARGET_MET" if target_met else "EXECUTED_PARTIAL" if all_nonempty else "PARTIAL_OR_UNKNOWN",
        "fixture": {"home_team_id": home_team_id, "away_team_id": away_team_id,
                    "kickoff_utc": kickoff.isoformat()},
        "eligibility_cutoff_utc": cutoff.isoformat(),
        "run1_run2l_independence": "FOUR_SEPARATE_PROVIDER_ACQUISITIONS_VERIFIED" if independence else "BLOCKED_INDEPENDENCE",
        "windows": windows, "sample_counts": counts, "source_ledger": ledger,
        "provider_failures": failures,
        "t_minus_10": "NOT_CAPTURED; on-demand history retrieval is not an exact stadium-local kickoff-minus-10 snapshot",
        "consumer_status": {
            "recent_scoreline_evidence": "ACQUIRED" if all_nonempty else "PARTIAL_OR_UNKNOWN",
            "opponent_quality_adjustment": "NOT_DERIVED",
            "player_lineup_injury_coach_evidence": "NOT_BOUND_TO_HISTORY_WINDOWS",
            "event_timeline_draw_behaviour": "NOT_DERIVED",
            "four_engine_numeric_consumption": "NOT_EXECUTED",
            "prediction_release": "BLOCKED_UNTIL_FEATURE_BUILDERS_AND_ALL_ENGINE_INPUT_GATES_PASS",
        },
        "policy": "No score or missing field is imputed; only regulation-time FT rows are accepted; Run2-L uses separate requests.",
    }
