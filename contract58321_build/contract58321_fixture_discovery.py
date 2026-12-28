"""AMD282: resolve a fixture from team names using live API-Football evidence.

The resolver is deliberately conservative: exact normalized team-name matches,
a common fixture ID returned independently by both team queries, an upcoming
fixture, and an explicit venue timezone are required. No guessed IDs or fixtures.
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx


BASE = "https://v3.football.api-sports.io"


class FixtureDiscoveryError(RuntimeError):
    pass


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _request(client: httpx.Client, key: str, path: str,
             params: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
    url = BASE.rstrip("/") + "/" + path.lstrip("/")
    response = client.get(url, headers={"x-apisports-key": key}, params=params)
    retrieved = datetime.now(timezone.utc).isoformat()
    if response.status_code in (401, 403):
        raise FixtureDiscoveryError("API_FOOTBALL_AUTH_OR_PLAN_RESTRICTED")
    if response.status_code == 429:
        raise FixtureDiscoveryError("API_FOOTBALL_RATE_LIMITED")
    if response.status_code != 200:
        raise FixtureDiscoveryError(f"API_FOOTBALL_HTTP_{response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise FixtureDiscoveryError("API_FOOTBALL_INVALID_JSON") from exc
    if not isinstance(payload, dict) or payload.get("errors"):
        raise FixtureDiscoveryError("API_FOOTBALL_PROVIDER_ERROR")
    if not isinstance(payload.get("response"), list):
        raise FixtureDiscoveryError("API_FOOTBALL_INVALID_RESPONSE_SHAPE")
    return payload, retrieved, str(response.request.url)


def _resolve_team(payload: dict[str, Any], requested: str) -> dict[str, Any]:
    exact = {}
    for item in payload["response"]:
        team = item.get("team") or {}
        name = team.get("name")
        ident = team.get("id")
        if isinstance(name, str) and isinstance(ident, int) and _norm(name) == _norm(requested):
            exact[ident] = {
                "id": ident, "name": name, "country": team.get("country"),
                "code": team.get("code"),
            }
    if len(exact) != 1:
        raise FixtureDiscoveryError(
            "TEAM_NAME_AMBIGUOUS" if exact else "TEAM_NAME_NOT_FOUND"
        )
    return next(iter(exact.values()))


def discover_fixture_by_names(
    home_team_name: str,
    away_team_name: str,
    *,
    timezone_name: str = "Europe/Amsterdam",
    days_ahead: int = 45,
    timeout_seconds: float = 15.0,
    api_key: str | None = None,
    client: httpx.Client | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Discover one upcoming fixture by names; no prediction is run here."""
    if not isinstance(home_team_name, str) or not home_team_name.strip():
        raise ValueError("home_team_name is required")
    if not isinstance(away_team_name, str) or not away_team_name.strip():
        raise ValueError("away_team_name is required")
    if _norm(home_team_name) == _norm(away_team_name):
        raise ValueError("home and away team names must differ")
    if not 1 <= days_ahead <= 120:
        raise ValueError("days_ahead must be between 1 and 120")
    if not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(timezone_name)
    except Exception as exc:
        raise ValueError("timezone_name must be a valid IANA timezone") from exc

    key = (api_key if api_key is not None else os.getenv("API_FOOTBALL_KEY", "")).strip()
    if not key:
        return {
            "status": "UNKNOWN_PROVIDER_CREDENTIAL_MISSING",
            "required_secret": "API_FOOTBALL_KEY",
            "fixture": None,
            "source_ledger": [],
        }

    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now_utc must be timezone-aware")
    now = now.astimezone(timezone.utc)
    end = now + timedelta(days=days_ahead)
    owned_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, follow_redirects=False)
    ledger: list[dict[str, Any]] = []
    try:
        home_payload, home_retrieved, home_url = _request(
            http, key, "teams", {"search": home_team_name.strip()})
        ledger.append({
            "source_id": "api-football:team-search:home",
            "provider": "API-Football", "url": home_url,
            "retrieved_at_utc": home_retrieved, "http_status": 200,
            "payload_sha256": __import__("hashlib").sha256(
                httpx.Response(200, json=home_payload).content).hexdigest(),
        })
        away_payload, away_retrieved, away_url = _request(
            http, key, "teams", {"search": away_team_name.strip()})
        ledger.append({
            "source_id": "api-football:team-search:away",
            "provider": "API-Football", "url": away_url,
            "retrieved_at_utc": away_retrieved, "http_status": 200,
            "payload_sha256": __import__("hashlib").sha256(
                httpx.Response(200, json=away_payload).content).hexdigest(),
        })
        home = _resolve_team(home_payload, home_team_name)
        away = _resolve_team(away_payload, away_team_name)
        if home["id"] == away["id"]:
            raise FixtureDiscoveryError("HOME_AWAY_TEAM_ID_COLLISION")

        home_fixtures, home_time, home_fixture_url = _request(
            http, key, "fixtures",
            {"team": home["id"], "next": 20, "timezone": timezone_name})
        ledger.append({
            "source_id": f"api-football:upcoming-fixtures:team:{home['id']}",
            "provider": "API-Football", "url": home_fixture_url,
            "retrieved_at_utc": home_time, "http_status": 200,
            "payload_sha256": __import__("hashlib").sha256(
                httpx.Response(200, json=home_fixtures).content).hexdigest(),
        })
        away_fixtures, away_time, away_fixture_url = _request(
            http, key, "fixtures",
            {"team": away["id"], "next": 20, "timezone": timezone_name})
        ledger.append({
            "source_id": f"api-football:upcoming-fixtures:team:{away['id']}",
            "provider": "API-Football", "url": away_fixture_url,
            "retrieved_at_utc": away_time, "http_status": 200,
            "payload_sha256": __import__("hashlib").sha256(
                httpx.Response(200, json=away_fixtures).content).hexdigest(),
        })

        away_by_id = {
            int((x.get("fixture") or {}).get("id")): x
            for x in away_fixtures["response"]
            if isinstance((x.get("fixture") or {}).get("id"), int)
        }
        candidates = []
        for item in home_fixtures["response"]:
            fixture = item.get("fixture") or {}
            teams = item.get("teams") or {}
            h, a = teams.get("home") or {}, teams.get("away") or {}
            fixture_id = fixture.get("id")
            if not isinstance(fixture_id, int) or fixture_id not in away_by_id:
                continue
            if h.get("id") != home["id"] or a.get("id") != away["id"]:
                continue
            date_raw = fixture.get("date")
            try:
                kickoff = datetime.fromisoformat(str(date_raw).replace("Z", "+00:00"))
                if kickoff.tzinfo is None:
                    continue
                kickoff = kickoff.astimezone(timezone.utc)
            except ValueError:
                continue
            if not now < kickoff <= end:
                continue
            if (fixture.get("status") or {}).get("short") not in {"NS", "TBD"}:
                continue
            candidates.append({
                "fixture_id": fixture_id,
                "kickoff_utc": kickoff.isoformat(),
                "kickoff_local": kickoff.astimezone(ZoneInfo(timezone_name)).isoformat(),
                "timezone": timezone_name,
                "venue": fixture.get("venue") or {},
                "referee": fixture.get("referee"),
                "status": (fixture.get("status") or {}).get("short"),
                "competition": item.get("league") or {},
                "home": {"id": home["id"], "name": h.get("name") or home["name"]},
                "away": {"id": away["id"], "name": a.get("name") or away["name"]},
            })
        if len(candidates) != 1:
            return {
                "status": "UNKNOWN_NO_UNIQUE_UPCOMING_FIXTURE" if not candidates
                          else "AMBIGUOUS_MULTIPLE_UPCOMING_FIXTURES",
                "candidate_count": len(candidates),
                "candidates": candidates[:10],
                "resolved_teams": {"home": home, "away": away},
                "source_ledger": ledger,
                "discovery_window": {"from_utc": now.isoformat(), "to_utc": end.isoformat()},
            }
        return {
            "status": "FIXTURE_DISCOVERED",
            "fixture": candidates[0],
            "resolved_teams": {"home": home, "away": away},
            "source_ledger": ledger,
            "discovery_window": {"from_utc": now.isoformat(), "to_utc": end.isoformat()},
            "limitations": [
                "API-Football team/fixture coverage depends on subscription and competition coverage.",
                "Discovery does not imply lineups, event timelines, T-10 capture, or calibrated prediction.",
            ],
        }
    finally:
        if owned_client:
            http.close()
