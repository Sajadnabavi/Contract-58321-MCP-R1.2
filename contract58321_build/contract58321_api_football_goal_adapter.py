"""AMD384: API-Football independent goal-event acquisition adapter.

The adapter requires an independently resolved API-Football fixture ID and
canonical fixture identity. It emits only a goal-sequence envelope.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any, Mapping
from urllib.parse import urlparse


class ApiFootballGoalAdapterError(ValueError):
    pass


def _sha256(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def fetch_api_football_goal_envelope(
    client: Any,
    *,
    base_url: str,
    api_key: str,
    fixture_id: int,
    fixture: Mapping[str, Any],
    home_team_id: int,
    away_team_id: int,
) -> dict[str, Any]:
    """Fetch and normalize a separate API-Football goal feed for one known fixture."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise ApiFootballGoalAdapterError("API-Football credential is missing")
    if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
        raise ApiFootballGoalAdapterError("API-Football fixture_id must be a positive integer")
    if (isinstance(home_team_id, bool) or not isinstance(home_team_id, int)
            or isinstance(away_team_id, bool) or not isinstance(away_team_id, int)
            or home_team_id <= 0 or away_team_id <= 0 or home_team_id == away_team_id):
        raise ApiFootballGoalAdapterError("distinct positive API-Football team IDs are required")
    if not isinstance(fixture, Mapping):
        raise ApiFootballGoalAdapterError("canonical fixture identity is required")
    required_fixture = ("kickoff_utc", "home_name", "away_name", "final_score")
    if any(fixture.get(key) in (None, "") for key in required_fixture):
        raise ApiFootballGoalAdapterError("canonical fixture identity is incomplete")
    parsed = urlparse(base_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ApiFootballGoalAdapterError("API-Football base URL must be HTTPS")
    origin_id = parsed.hostname.lower()
    url = base_url.rstrip("/") + "/fixtures/events"
    try:
        response = client.get(url, headers={"x-apisports-key": api_key},
                              params={"fixture": fixture_id})
        response.raise_for_status()
        raw = bytes(response.content)
        payload = response.json()
    except Exception as exc:
        # Never include credentials or request headers in the audit detail.
        raise ApiFootballGoalAdapterError(
            f"API_FOOTBALL_GOAL_EVENT_FETCH_FAILED:{type(exc).__name__}"
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), list):
        raise ApiFootballGoalAdapterError("API_FOOTBALL_GOAL_EVENT_RESPONSE_SCHEMA_INVALID")
    if payload.get("errors"):
        raise ApiFootballGoalAdapterError("API_FOOTBALL_GOAL_EVENT_PROVIDER_REPORTED_ERROR")

    ordered = sorted(payload["response"], key=lambda item: (
        int(((item.get("time") or {}).get("elapsed")) or 0),
        int(((item.get("time") or {}).get("extra")) or 0),
    ))
    home_score = away_score = 0
    events = []
    for item in ordered:
        if not isinstance(item, Mapping):
            raise ApiFootballGoalAdapterError("API_FOOTBALL_EVENT_ITEM_INVALID")
        if str(item.get("type", "")).casefold() != "goal":
            continue
        detail = str(item.get("detail") or "").casefold()
        if any(token in detail for token in ("missed", "cancelled", "disallowed", "overturned")):
            continue
        team = item.get("team") or {}
        team_id = team.get("id")
        if isinstance(team_id, bool) or not isinstance(team_id, int):
            raise ApiFootballGoalAdapterError("API_FOOTBALL_GOAL_TEAM_ID_MISSING")
        if team_id == home_team_id:
            side = "home"
            home_score += 1
        elif team_id == away_team_id:
            side = "away"
            away_score += 1
        else:
            raise ApiFootballGoalAdapterError("API_FOOTBALL_GOAL_TEAM_ID_NOT_IN_FIXTURE")
        tm = item.get("time") or {}
        elapsed, extra = tm.get("elapsed"), tm.get("extra") or 0
        if (isinstance(elapsed, bool) or not isinstance(elapsed, int)
                or isinstance(extra, bool) or not isinstance(extra, int)
                or elapsed < 0 or extra < 0):
            raise ApiFootballGoalAdapterError("API_FOOTBALL_GOAL_MINUTE_INVALID")
        events.append({
            "type": "goal", "minute": elapsed + extra, "team_side": side,
            "score_home": home_score, "score_away": away_score,
            "player_name": (item.get("player") or {}).get("name"),
            "detail": item.get("detail"),
        })

    score = fixture["final_score"]
    expected_home, expected_away = score.get("home"), score.get("away")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
           for v in (expected_home, expected_away)):
        raise ApiFootballGoalAdapterError("verified final score must contain non-negative integers")
    if (home_score, away_score) != (expected_home, expected_away):
        raise ApiFootballGoalAdapterError("API_FOOTBALL_GOAL_SEQUENCE_DOES_NOT_RECONCILE")
    captured_at = datetime.now(timezone.utc).isoformat()
    raw_hash = _sha256(raw)
    normalized_hash = sha256(json.dumps(
        events, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")).hexdigest()
    return {
        "provider": "API-Football",
        "origin_id": origin_id,
        "source_id": f"api-football:fixture:{fixture_id}:goal-events",
        "retrieved_at_utc": captured_at,
        "payload_sha256": raw_hash,
        "record_sha256": normalized_hash,
        "fixture": dict(fixture),
        "events": events,
        "events_complete": False,
        "scope": "GOAL_SEQUENCE_ONLY; other event classes remain UNKNOWN",
    }
