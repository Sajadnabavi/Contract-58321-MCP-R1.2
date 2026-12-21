"""Multi-provider football evidence acquisition for Contract 58321.

Uses optional free-tier API-Football and PitchAPI credentials. Provider claims are
not treated as verified until an actual response is received. Missing credentials,
coverage gaps, nulls and provider errors remain explicit. No prediction parameters
are inferred in this module.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import httpx


class EvidenceProviderError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_json(client: httpx.Client, base: str, path: str, *,
              headers: dict[str, str], params: dict[str, Any] | None = None) -> tuple[Any, str]:
    url = base.rstrip("/") + "/" + path.lstrip("/")
    response = client.get(url, headers=headers, params=params)
    retrieved = _now()
    if response.status_code in (401, 403):
        raise EvidenceProviderError(f"AUTH_OR_PLAN_RESTRICTED:{response.status_code}")
    if response.status_code == 404:
        raise EvidenceProviderError("RESOURCE_NOT_FOUND_OR_COVERAGE_UNAVAILABLE")
    if response.status_code == 429:
        raise EvidenceProviderError("RATE_LIMITED")
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise EvidenceProviderError("INVALID_JSON_RESPONSE") from exc
    return payload, retrieved


def _api_football(client: httpx.Client, fixture_id: int,
                  home_team_id: int, away_team_id: int, season: int) -> dict[str, Any]:
    key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not key:
        return {"status": "NOT_CONNECTED_KEY_REQUIRED", "provider": "API-Football",
                "required_secret": "API_FOOTBALL_KEY", "data": {}}
    base = os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io")
    headers = {"x-apisports-key": key}
    requests = {
        "fixture": ("fixtures", {"id": fixture_id}),
        "lineups_and_bench": ("fixtures/lineups", {"fixture": fixture_id}),
        "events_and_substitutions": ("fixtures/events", {"fixture": fixture_id}),
        "match_statistics": ("fixtures/statistics", {"fixture": fixture_id}),
        "injuries_and_sidelined": ("injuries", {"fixture": fixture_id}),
        "home_squad_and_player_stats": ("players", {"team": home_team_id, "season": season}),
        "away_squad_and_player_stats": ("players", {"team": away_team_id, "season": season}),
        "home_coach_identity": ("coachs", {"team": home_team_id}),
        "away_coach_identity": ("coachs", {"team": away_team_id}),
    }
    data, ledger, statuses = {}, [], {}
    for field, (path, params) in requests.items():
        try:
            payload, retrieved = _get_json(client, base, path, headers=headers, params=params)
            data[field] = payload
            ledger.append({
                "source_id": f"api-football:{field}:{fixture_id}",
                "provider": "API-Football",
                "url": base.rstrip("/") + "/" + path + "?" + urlencode(params),
                "retrieved_at_utc": retrieved,
                "evidence_class": "REAL_PROVIDER_RESPONSE",
                "http_status": 200,
                "request_parameters": params,
            })
            statuses[field] = "RETRIEVED"
        except (httpx.HTTPError, EvidenceProviderError) as exc:
            statuses[field] = "UNAVAILABLE_OR_ERROR"
            data[field] = {"status": "UNAVAILABLE", "reason": str(exc)}
    return {"status": "PARTIAL" if any(v != "RETRIEVED" for v in statuses.values()) else "RETRIEVED",
            "provider": "API-Football", "field_status": statuses,
            "source_ledger": ledger, "data": data}


def _pitchapi(client: httpx.Client, match_id: str) -> dict[str, Any]:
    key = os.getenv("PITCHAPI_API_KEY", "").strip()
    if not key:
        return {"status": "NOT_CONNECTED_KEY_REQUIRED", "provider": "PitchAPI",
                "required_secret": "PITCHAPI_API_KEY", "data": {}}
    base = os.getenv("PITCHAPI_BASE_URL", "https://api.pitchapi.dev/v1")
    headers = {"X-API-KEY": key}
    paths = {
        "match": f"matches/{match_id}",
        "lineups": f"matches/{match_id}/lineups",
        "shots_xg": f"matches/{match_id}/shots",
        "events": f"matches/{match_id}/events",
        "player_statistics_minutes": f"matches/{match_id}/players",
        "advanced_team_player_metrics": f"matches/{match_id}/advanced",
    }
    data, ledger, statuses = {}, [], {}
    for field, path in paths.items():
        try:
            payload, retrieved = _get_json(client, base, path, headers=headers)
            data[field] = payload
            ledger.append({
                "source_id": f"pitchapi:{field}:{match_id}",
                "provider": "PitchAPI",
                "url": base.rstrip("/") + "/" + path,
                "retrieved_at_utc": retrieved,
                "evidence_class": "REAL_PROVIDER_RESPONSE",
                "http_status": 200,
            })
            statuses[field] = "RETRIEVED"
        except (httpx.HTTPError, EvidenceProviderError) as exc:
            statuses[field] = "UNAVAILABLE_OR_ERROR"
            data[field] = {"status": "UNAVAILABLE", "reason": str(exc)}
    return {"status": "PARTIAL" if any(v != "RETRIEVED" for v in statuses.values()) else "RETRIEVED",
            "provider": "PitchAPI", "field_status": statuses,
            "source_ledger": ledger, "data": data}



def _statsbomb_open_data(client: httpx.Client, competition_id: int,
                         season_id: int, match_id: int) -> dict[str, Any]:
    """Fetch a historical StatsBomb open-data match; only published matches are available."""
    base = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
    paths = {
        "competitions_catalogue": "competitions.json",
        "season_matches": f"matches/{competition_id}/{season_id}.json",
        "events": f"events/{match_id}.json",
        "lineups": f"lineups/{match_id}.json",
    }
    data, ledger, statuses = {}, [], {}
    for field, path in paths.items():
        try:
            payload, retrieved = _get_json(client, base, path, headers={})
            data[field] = payload
            ledger.append({
                "source_id": f"statsbomb-open-data:{field}:{match_id}",
                "provider": "StatsBomb Open Data",
                "url": base + "/" + path,
                "retrieved_at_utc": retrieved,
                "evidence_class": "REAL_PUBLIC_HISTORICAL_DATA",
                "http_status": 200,
                "license_note": "Public research dataset; attribute StatsBomb and follow repository terms.",
            })
            statuses[field] = "RETRIEVED"
        except (httpx.HTTPError, EvidenceProviderError) as exc:
            statuses[field] = "UNAVAILABLE_OR_NOT_IN_OPEN_DATA"
            data[field] = {"status": "UNAVAILABLE", "reason": str(exc)}
    matches = data.get("season_matches", [])
    if isinstance(matches, list):
        match = next((x for x in matches if int(x.get("match_id", -1)) == match_id), None)
    else:
        match = None
    if match is None and statuses.get("season_matches") == "RETRIEVED":
        statuses["match_identity_check"] = "MATCH_ID_NOT_IN_SPECIFIED_COMPETITION_SEASON"
        data["events"] = {"status": "REJECTED_IDENTITY_MISMATCH"}
        data["lineups"] = {"status": "REJECTED_IDENTITY_MISMATCH"}
        ledger = [x for x in ledger if not x["source_id"].endswith((":events:" + str(match_id), ":lineups:" + str(match_id)))]
    else:
        statuses["match_identity_check"] = "VERIFIED_IN_SPECIFIED_COMPETITION_SEASON" if match else "UNKNOWN"
    return {
        "status": "PARTIAL" if any(v != "RETRIEVED" and v != "VERIFIED_IN_SPECIFIED_COMPETITION_SEASON" for v in statuses.values()) else "RETRIEVED",
        "provider": "StatsBomb Open Data",
        "temporal_scope": "HISTORICAL_ONLY_SELECTED_COMPETITIONS_NOT_LIVE_OR_COMPLETE_LEAGUE_COVERAGE",
        "field_status": statuses,
        "matched_fixture": match,
        "source_ledger": ledger,
        "data": data,
    }


def _statsbomb_open_data(client: httpx.Client, competition_id: int,
                         season_id: int, match_id: int) -> dict[str, Any]:
    """Fetch a historical StatsBomb open-data match; only published matches are available."""
    base = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
    paths = {
        "competitions_catalogue": "competitions.json",
        "season_matches": f"matches/{competition_id}/{season_id}.json",
        "events": f"events/{match_id}.json",
        "lineups": f"lineups/{match_id}.json",
    }
    data, ledger, statuses = {}, [], {}
    for field, path in paths.items():
        try:
            payload, retrieved = _get_json(client, base, path, headers={})
            data[field] = payload
            ledger.append({
                "source_id": f"statsbomb-open-data:{field}:{match_id}",
                "provider": "StatsBomb Open Data",
                "url": base + "/" + path,
                "retrieved_at_utc": retrieved,
                "evidence_class": "REAL_PUBLIC_HISTORICAL_DATA",
                "http_status": 200,
                "license_note": "Public research dataset; attribute StatsBomb and follow repository terms.",
            })
            statuses[field] = "RETRIEVED"
        except (httpx.HTTPError, EvidenceProviderError) as exc:
            statuses[field] = "UNAVAILABLE_OR_NOT_IN_OPEN_DATA"
            data[field] = {"status": "UNAVAILABLE", "reason": str(exc)}
    matches = data.get("season_matches", [])
    if isinstance(matches, list):
        match = next((x for x in matches if int(x.get("match_id", -1)) == match_id), None)
    else:
        match = None
    if match is None and statuses.get("season_matches") == "RETRIEVED":
        statuses["match_identity_check"] = "MATCH_ID_NOT_IN_SPECIFIED_COMPETITION_SEASON"
        data["events"] = {"status": "REJECTED_IDENTITY_MISMATCH"}
        data["lineups"] = {"status": "REJECTED_IDENTITY_MISMATCH"}
        ledger = [x for x in ledger if not x["source_id"].endswith((":events:" + str(match_id), ":lineups:" + str(match_id)))]
    else:
        statuses["match_identity_check"] = "VERIFIED_IN_SPECIFIED_COMPETITION_SEASON" if match else "UNKNOWN"
    return {
        "status": "PARTIAL" if any(v != "RETRIEVED" and v != "VERIFIED_IN_SPECIFIED_COMPETITION_SEASON" for v in statuses.values()) else "RETRIEVED",
        "provider": "StatsBomb Open Data",
        "temporal_scope": "HISTORICAL_ONLY_SELECTED_COMPETITIONS_NOT_LIVE_OR_COMPLETE_LEAGUE_COVERAGE",
        "field_status": statuses,
        "matched_fixture": match,
        "source_ledger": ledger,
        "data": data,
    }

def acquire_multi_provider_match_evidence(
    *, api_football_fixture_id: int, home_team_id: int, away_team_id: int,
    season: int, pitchapi_match_id: str | None = None,
    statsbomb_competition_id: int | None = None, statsbomb_season_id: int | None = None,
    statsbomb_match_id: int | None = None, timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    if min(api_football_fixture_id, home_team_id, away_team_id, season) <= 0:
        raise ValueError("fixture, team and season IDs must be positive integers")
    sb_ids = (statsbomb_competition_id, statsbomb_season_id, statsbomb_match_id)
    if any(x is not None for x in sb_ids) and not all(isinstance(x, int) and x > 0 for x in sb_ids):
        raise ValueError("StatsBomb competition, season and match IDs must be supplied together as positive integers")
    if home_team_id == away_team_id:
        raise ValueError("home and away team IDs must differ")
    if not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60")
    started = _now()
    with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as client:
        api = _api_football(client, api_football_fixture_id, home_team_id, away_team_id, season)
        pitch = _pitchapi(client, pitchapi_match_id) if pitchapi_match_id else {
            "status": "NOT_REQUESTED_MATCH_ID_MISSING", "provider": "PitchAPI", "data": {}}
        statsbomb = _statsbomb_open_data(client, statsbomb_competition_id, statsbomb_season_id, statsbomb_match_id) if all(sb_ids) else {
            "status": "NOT_REQUESTED_IDS_MISSING", "provider": "StatsBomb Open Data", "data": {}}
    ledger = api.get("source_ledger", []) + pitch.get("source_ledger", []) + statsbomb.get("source_ledger", []) + statsbomb.get("source_ledger", [])
    api_fields = api.get("field_status", {})
    pitch_fields = pitch.get("field_status", {})
    return {
        "contract": "58321",
        "module": "MULTI_PROVIDER_MATCH_EVIDENCE_ACQUISITION",
        "status": "EXECUTED_PARTIAL" if ledger else "NOT_CONNECTED_NO_PROVIDER_CREDENTIALS",
        "started_at_utc": started,
        "completed_at_utc": _now(),
        "identity": {"api_football_fixture_id": api_football_fixture_id,
                     "home_team_id": home_team_id, "away_team_id": away_team_id,
                     "season": season, "pitchapi_match_id": pitchapi_match_id},
        "providers": {"api_football": api, "pitchapi": pitch, "statsbomb_open_data": statsbomb},
        "source_ledger": ledger,
        "field_coverage": {
            "fixture_identity_and_schedule": api_fields.get("fixture", "UNKNOWN"),
            "confirmed_lineups_and_bench": {
                "api_football": api_fields.get("lineups_and_bench", "UNKNOWN"),
                "pitchapi": pitch_fields.get("lineups", "UNKNOWN")},
            "events_and_substitutions": {
                "api_football": api_fields.get("events_and_substitutions", "UNKNOWN"),
                "pitchapi": pitch_fields.get("events", "UNKNOWN")},
            "shots_and_xg": pitch_fields.get("shots_xg", "UNKNOWN"),
            "player_minutes_and_statistics": {
                "api_football": api_fields.get("home_squad_and_player_stats", "UNKNOWN"),
                "pitchapi": pitch_fields.get("player_statistics_minutes", "UNKNOWN")},
            "injuries_and_sidelined": api_fields.get("injuries_and_sidelined", "UNKNOWN"),
            "coach_identity": {
                "home": api_fields.get("home_coach_identity", "UNKNOWN"),
                "away": api_fields.get("away_coach_identity", "UNKNOWN")},
            "coach_tenure_and_tactical_regime": "UNKNOWN_NOT_PROVIDED_BY_MATCH_FEEDS",
            "opponent_quality_adjustment": "NOT_DERIVED_REQUIRES_HISTORICAL_OPPONENT_FEATURES",
            "historical_event_and_shot_xg": statsbomb.get("field_status", {}).get("events", "UNKNOWN"),
            "historical_lineups": statsbomb.get("field_status", {}).get("lineups", "UNKNOWN"),\n            "historical_event_and_lineup_data": statsbomb.get("field_status", {}).get("events", "UNKNOWN"),
            "exact_stadium_t10": "NOT_CAPTURED_BY_THIS_ON_DEMAND_TOOL",
        },
        "consumer_status": {
            "raw_evidence_acquired": "EXECUTED" if ledger else "NOT_EXECUTED",
            "validated_feature_builder": "NOT_IMPLEMENTED",
            "four_engine_numeric_consumption": "NOT_EXECUTED",
            "prediction_or_simulation": "NOT_RUN",
        },
        "policy": "FREE_ONLY; NO_PAID_PLAN_OR_OVERAGE; MISSING_FIELDS_REMAIN_UNKNOWN",
        "statsbomb_attribution_required": "Credit StatsBomb and follow its open-data terms whenever its data is used or shared."\n        "statsbomb_attribution_required": "Credit StatsBomb and follow its open-data terms whenever its data is used or shared."
    }
