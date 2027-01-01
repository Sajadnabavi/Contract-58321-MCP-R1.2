"""AMD294 provider-to-feature acquisition bridge.

Four separate API-Football history requests feed the provenance-first AMD293
feature builder. Provider failures are isolated by window and endpoint.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

import httpx

from contract58321_evidence_brain import build_evidence_brain, WINDOWS
from contract58321_recovery import recover_feature_until_valid
from contract58321_openligadb import fetch_league_matches, normalize_goal_events, resolve_team_names, team_form
from contract58321_fixture_resolver_amd385 import crosscheck_openligadb_match


class AcquisitionError(ValueError):
    pass


class _RateLimitClient:
    """Stop sending API-Football requests after the provider reports quota exhaustion."""
    def __init__(self, client: Any):
        self.client = client
        self.rate_limited = False
        self.requests_made = 0

    def get(self, *args, **kwargs):
        if self.rate_limited:
            raise AcquisitionError("API_FOOTBALL_RATE_LIMIT_CIRCUIT_OPEN")
        self.requests_made += 1
        response = self.client.get(*args, **kwargs)
        if getattr(response, "status_code", 200) == 429:
            self.rate_limited = True
        return response


def _hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(raw.encode()).hexdigest()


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
    if getattr(client, "rate_limited", False):
        raise AcquisitionError("API_FOOTBALL_RATE_LIMIT_CIRCUIT_OPEN")
    response = client.get(
        base.rstrip("/") + "/" + endpoint.lstrip("/"),
        headers={"x-apisports-key": key}, params=dict(params),
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise AcquisitionError(f"INVALID_JSON:{endpoint}") from exc
    if not isinstance(payload, dict):
        raise AcquisitionError(f"PROVIDER_ERROR:{endpoint}")
    if payload.get("errors"):
        errors = str(payload.get("errors")).lower()
        if any(token in errors for token in ("rate limit", "request limit", "too many requests", "quota")):
            try:
                client.rate_limited = True
            except Exception:
                pass
        raise AcquisitionError(f"PROVIDER_ERROR:{endpoint}")
    if not isinstance(payload.get("response"), list):
        raise AcquisitionError(f"INVALID_RESPONSE_SHAPE:{endpoint}")
    return payload, sha256(response.content).hexdigest()


def _fixture_identity(item: Mapping[str, Any]):
    fixture = item.get("fixture") or {}
    teams = item.get("teams") or {}
    home, away = teams.get("home") or {}, teams.get("away") or {}
    status = (fixture.get("status") or {}).get("short")
    # Strict 90-minute historical scope: exclude extra-time and shootout matches.
    if status != "FT" or not fixture.get("id") or not fixture.get("date") or not home.get("id") or not away.get("id"):
        return None
    goals = item.get("goals") or {}
    fulltime = (item.get("score") or {}).get("fulltime") or {}
    hg = fulltime.get("home") if isinstance(fulltime.get("home"), int) else goals.get("home")
    ag = fulltime.get("away") if isinstance(fulltime.get("away"), int) else goals.get("away")
    if not isinstance(hg, int) or isinstance(hg, bool) or not isinstance(ag, int) or isinstance(ag, bool):
        return None
    return (str(fixture["id"]), str(fixture["date"]), str(home["id"]),
            str(away["id"]), hg, ag)


def _team_stats(payload: Mapping[str, Any], team_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    aliases = {
        "Total Shots": "shots", "Shots on Goal": "shots_on_target",
        "Ball Possession": "possession_pct", "Passes %": "pass_accuracy_pct",
        "Duels %": "duel_win_pct", "Corners": "corners", "Fouls": "fouls",
        "Offsides": "offsides", "Total Tackles": "tackles",
        "Interceptions": "interceptions", "Blocked Shots": "blocks",
        "Clearances": "clearances", "Expected Goals": "xg", "expected_goals": "xg",
        "Big Chances": "big_chances", "Big Chances Created": "big_chances_created",
        "Shots insidebox": "shots_inside_box", "Shots Insidebox": "shots_inside_box",
        "Shots outsidebox": "shots_outside_box", "Shots Outsidebox": "shots_outside_box",
        "Goalkeeper Saves": "saves", "Total Passes": "passes",
        "Accurate Passes": "accurate_passes", "Total Crosses": "crosses",
        "Accurate Crosses": "accurate_crosses", "Key Passes": "key_passes",
        "Ball Recoveries": "recoveries", "Dribbles": "dribbles",
        "Successful Dribbles": "dribbles_successful", "Total Duels": "duels",
        "Duels Won": "duels_won", "Aerial Duels Won": "aerial_duels_won",
        "Ground Duels Won": "ground_duels_won", "Long Balls": "long_balls",
        "Accurate Long Balls": "accurate_long_balls", "Through Balls": "through_balls",
        "Passes into final third": "passes_final_third",
    }
    by_id: dict[str, dict[str, Any]] = {}
    for side in payload.get("response") or []:
        tid = str((side.get("team") or {}).get("id"))
        stats: dict[str, Any] = {}
        for stat in side.get("statistics") or []:
            key, value = aliases.get(stat.get("type")), stat.get("value")
            if not key or value is None:
                continue
            if isinstance(value, str) and value.endswith("%"):
                value = value[:-1]
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            stats[key] = int(number) if number.is_integer() and key not in {
                "possession_pct", "pass_accuracy_pct", "duel_win_pct"
            } else number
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
    out, goals_seen = [], 0
    for event in ordered:
        team = event.get("team") or {}
        tid = str(team.get("id"))
        detail = str(event.get("detail") or "").lower()
        kind = str(event.get("type") or "").lower()
        is_goal = kind == "goal" and not any(token in detail for token in ("missed", "cancelled", "disallowed", "overturned"))
        if is_goal and tid in score:
            score[tid] += 1
            goals_seen += 1
        tm = event.get("time") or {}
        minute = int(tm.get("elapsed") or 0) + int(tm.get("extra") or 0)
        player = event.get("player") or {}
        assist = event.get("assist") or {}
        normalized_kind = "goal" if is_goal else "non_goal_attempt" if kind == "goal" else kind
        out.append({
            "minute": minute, "type": normalized_kind,
            "team_id": tid, "detail": detail,
            "player_id": player.get("id"), "player_name": player.get("name"),
            "assist_id": assist.get("id"), "assist_name": assist.get("name"),
            "score_home": score[str(home_id)], "score_away": score[str(away_id)],
        })
    complete = goals_seen == final_home + final_away and (
        score[str(home_id)] == final_home and score[str(away_id)] == final_away
    )
    return out, complete


def _player_snapshot(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    players = []
    for side in payload.get("response") or []:
        team = side.get("team") or {}
        for item in side.get("players") or []:
            player = item.get("player") or {}
            stats_rows = item.get("statistics") or []
            stats = stats_rows[0] if stats_rows else {}
            games = stats.get("games") or {}
            shots = stats.get("shots") or {}
            goals = stats.get("goals") or {}
            passes = stats.get("passes") or {}
            tackles = stats.get("tackles") or {}
            duels = stats.get("duels") or {}
            dribbles = stats.get("dribbles") or {}
            fouls = stats.get("fouls") or {}
            cards = stats.get("cards") or {}
            players.append({
                "player_id": player.get("id"), "player_name": player.get("name"),
                "team_id": team.get("id"), "position": games.get("position"),
                "minutes": games.get("minutes"), "rating": games.get("rating"),
                "started": games.get("captain") is True or games.get("substitute") is False,
                "captain": games.get("captain"), "substitute": games.get("substitute"),
                "shots": shots.get("total"), "shots_on_target": shots.get("on"),
                "goals": goals.get("total"), "assists": goals.get("assists"),
                "passes": passes.get("total"), "key_passes": passes.get("key"),
                "tackles": tackles.get("total"), "interceptions": tackles.get("interceptions"),
                "blocks": tackles.get("blocks"), "duels": duels.get("total"),
                "duels_won": duels.get("won"), "dribble_attempts": dribbles.get("attempts"),
                "dribbles_successful": dribbles.get("success"),
                "fouls_committed": fouls.get("committed"), "fouls_drawn": fouls.get("drawn"),
                "yellow_cards": cards.get("yellow"), "red_cards": cards.get("red"),
            })
    return players


def _lineup_snapshot(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{
        "team_id": (side.get("team") or {}).get("id"),
        "team_name": (side.get("team") or {}).get("name"),
        "formation": side.get("formation"),
        "coach": {"id": (side.get("coach") or {}).get("id"),
                  "name": (side.get("coach") or {}).get("name")},
        "startXI": side.get("startXI") or [],
        "substitutes": side.get("substitutes") or [],
    } for side in payload.get("response") or []]


def _acquire_window(client: httpx.Client, *, key: str, base: str, team_id: int,
                    cutoff: datetime, venue_filter: str | None,
                    window_name: str, season: int | None,
                    max_candidates: int = 50) -> dict[str, Any]:
    params: dict[str, Any] = {"team": team_id, "last": max_candidates,
                              "to": cutoff.date().isoformat()}
    try:
        payload, digest = _get(client, base, key, "fixtures", params)
    except (httpx.HTTPError, AcquisitionError) as exc:
        return {
            "window": window_name, "team_id": team_id, "venue_filter": venue_filter,
            "acquisition_id": _hash({"window": window_name, "team": team_id,
                                     "cutoff": cutoff.isoformat(), "error": str(exc)}),
            "requested_candidate_count": max_candidates, "sample_count": 0,
            "target_count": 5, "sample_target_met": False,
            "status": "UNKNOWN_PROVIDER_HISTORY_UNAVAILABLE", "error": str(exc),
            "selected_provider": "API-Football", "matches": [], "source_ledger": [],
        }

    candidates = []
    for item in payload["response"]:
        ident = _fixture_identity(item)
        if ident is None:
            continue
        mid, date, home_id, away_id, hg, ag = ident
        match_time = _utc(date)
        if match_time >= cutoff or str(team_id) not in {home_id, away_id}:
            continue
        venue = "home" if home_id == str(team_id) else "away"
        if venue_filter and venue != venue_filter:
            continue
        candidates.append({
            "match_id": mid, "match_utc": match_time.isoformat(),
            "home_id": int(home_id), "away_id": int(away_id),
            "venue": venue, "goals_home": hg, "goals_away": ag,
            "goals_for": hg if venue == "home" else ag,
            "goals_against": ag if venue == "home" else hg,
            "fixture_payload": item,
        })
    candidates.sort(key=lambda x: x["match_utc"], reverse=True)
    candidates = candidates[:5]
    acquisition_id = _hash({
        "window": window_name, "team": team_id, "cutoff": cutoff.isoformat(),
        "retrieved_payload": digest,
    })
    now = datetime.now(timezone.utc).isoformat()
    ledger = [{
        "source_id": f"api-football:{window_name}:team:{team_id}",
        "provider": "API-Football", "endpoint": "fixtures",
        "retrieved_at_utc": now, "payload_sha256": digest,
        "request_parameters": params,
        "evidence_record_id": f"{acquisition_id}:fixture-list",
    }]
    normalized = []
    for row in candidates:
        fid = int(row["match_id"])
        detail_status: dict[str, str] = {}
        try:
            stats_payload, stats_hash = _get(client, base, key, "fixtures/statistics", {"fixture": fid})
            own_stats, opp_stats = _team_stats(stats_payload, team_id)
            detail_status["statistics"] = "RETRIEVED"
        except (httpx.HTTPError, AcquisitionError) as exc:
            stats_hash, own_stats, opp_stats = "", {}, {}
            detail_status["statistics"] = f"UNKNOWN:{exc}"
        try:
            events_payload, events_hash = _get(client, base, key, "fixtures/events", {"fixture": fid})
            events, events_complete = _event_timeline(
                events_payload, row["home_id"], row["away_id"],
                row["goals_home"], row["goals_away"],
            )
            detail_status["events"] = "RETRIEVED_COMPLETE" if events_complete else "RETRIEVED_NOT_RECONCILED"
        except (httpx.HTTPError, AcquisitionError) as exc:
            events_hash, events, events_complete = "", [], False
            detail_status["events"] = f"UNKNOWN:{exc}"
        try:
            lineup_payload, lineup_hash = _get(client, base, key, "fixtures/lineups", {"fixture": fid})
            lineups = _lineup_snapshot(lineup_payload)
            detail_status["lineups"] = "RETRIEVED"
        except (httpx.HTTPError, AcquisitionError) as exc:
            lineup_hash, lineups = "", []
            detail_status["lineups"] = f"UNKNOWN:{exc}"
        try:
            player_payload, player_hash = _get(client, base, key, "fixtures/players", {"fixture": fid})
            player_stats = _player_snapshot(player_payload)
            detail_status["player_stats"] = "RETRIEVED"
        except (httpx.HTTPError, AcquisitionError) as exc:
            player_hash, player_stats = "", []
            detail_status["player_stats"] = f"UNKNOWN:{exc}"

        source = f"api-football:{window_name}:fixture:{fid}"
        evidence = f"{acquisition_id}:fixture:{fid}"
        for category, endpoint, digest_value in (
            ("statistics", "fixtures/statistics", stats_hash),
            ("events", "fixtures/events", events_hash),
            ("lineups", "fixtures/lineups", lineup_hash),
            ("player_stats", "fixtures/players", player_hash),
        ):
            ledger.append({
                "source_id": f"{source}:{category}", "provider": "API-Football",
                "endpoint": endpoint, "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "payload_sha256": digest_value or None, "status": detail_status[category],
                "evidence_record_id": f"{evidence}:{category}",
            })
        normalized.append({
            "match_id": str(fid), "match_utc": row["match_utc"],
            "team_id": str(team_id),
            "opponent_id": str(row["away_id"] if row["venue"] == "home" else row["home_id"]),
            "venue": row["venue"], "team_is_home": row["venue"] == "home",
            "source_id": source, "evidence_record_id": evidence,
            "goals_for": row["goals_for"], "goals_against": row["goals_against"],
            "minutes": 90, "team_stats": own_stats, "opponent_stats": opp_stats,
            "events": events, "events_complete": events_complete,
            "lineups": lineups, "player_stats": player_stats, "detail_status": detail_status,
            "event_source_hash": events_hash or None,
            "statistics_source_hash": stats_hash or None,
            "lineup_source_hash": lineup_hash or None,
            "raw_fixture_hash": _hash(row["fixture_payload"]),
        })
    count = len(normalized)
    return {
        "window": window_name, "team_id": team_id, "venue_filter": venue_filter,
        "selected_provider": "API-Football",
        "acquisition_id": acquisition_id, "requested_candidate_count": max_candidates,
        "sample_count": count, "target_count": 5, "sample_target_met": count == 5,
        "status": "ACQUIRED" if count == 5 else "PARTIAL_LOW_SAMPLE" if count else "UNKNOWN_NO_VERIFIED_MATCHES",
        "matches": normalized, "source_ledger": ledger,
        "fixture_list_payload_sha256": digest,
    }


def _fetch_openligadb_snapshot(league: str, season: int) -> dict[str, Any]:
    """Prefer a live OpenLigaDB snapshot; use only a verified committed cache on network failure."""
    try:
        snapshot = fetch_league_matches(league, season)
        snapshot = dict(snapshot)
        snapshot["cache_status"] = "LIVE_SOURCE_SNAPSHOT"
        if not snapshot.get("payload_sha256"):
            snapshot["payload_sha256"] = _hash(snapshot.get("matches", []))
            snapshot["payload_hash_kind"] = "NORMALIZED_PROVIDER_OBJECT_SHA256"
        else:
            snapshot.setdefault("payload_hash_kind", "RAW_HTTP_RESPONSE_SHA256")
        return snapshot
    except Exception as live_error:
        slug = league.strip().lower()
        if not re.fullmatch(r"[a-z0-9_-]+", slug):
            raise AcquisitionError("INVALID_OPENLIGADB_LEAGUE_SHORTCUT") from live_error
        path = Path(__file__).parent / "data" / "openligadb" / f"{slug}-{season}.json"
        if not path.is_file():
            raise AcquisitionError(f"OPENLIGADB_UNAVAILABLE_NO_VERIFIED_CACHE:{live_error}") from live_error
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AcquisitionError("OPENLIGADB_CACHE_READ_OR_JSON_ERROR") from exc
        if (not isinstance(snapshot, dict) or snapshot.get("provider") != "OpenLigaDB"
                or str(snapshot.get("league_shortcut", "")).lower() != slug
                or snapshot.get("season") != season
                or not isinstance(snapshot.get("matches"), list)
                or snapshot.get("match_count") != len(snapshot["matches"])
                or not str(snapshot.get("source_url", "")).startswith("https://api.openligadb.de/")):
            raise AcquisitionError("OPENLIGADB_CACHE_PROVENANCE_OR_SCHEMA_MISMATCH")
        snapshot["cache_status"] = "CACHED_HISTORICAL_SNAPSHOT_NOT_T10"
        snapshot.setdefault("payload_sha256", _hash(snapshot.get("matches", [])))
        snapshot.setdefault("payload_hash_kind", "NORMALIZED_CACHE_CONTENT_SHA256")
        snapshot["live_fetch_error"] = str(live_error)
        snapshot["cache_path"] = str(path.name)
        return snapshot


def _openligadb_league_rows(snapshot: Mapping[str, Any], cutoff: datetime) -> list[dict[str, Any]]:
    """Build a pre-cutoff results-only opponent panel from one league-season snapshot."""
    rows = []
    for match in snapshot.get("matches", []):
        if not match.get("finished") or not match.get("full_time_score") or not match.get("kickoff"):
            continue
        try:
            played = _utc(match["kickoff"])
        except AcquisitionError:
            continue
        if played >= cutoff:
            continue
        home, away = match.get("home_team") or {}, match.get("away_team") or {}
        score = match.get("full_time_score") or {}
        hg, ag = score.get("home"), score.get("away")
        if home.get("id") is None or away.get("id") is None:
            continue
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (hg, ag)):
            continue
        mid = str(match.get("match_id"))
        rows.append({
            "match_utc": played.isoformat(),
            "home_team_id": str(home["id"]), "away_team_id": str(away["id"]),
            "home_goals": hg, "away_goals": ag,
            "source_id": f"openligadb:league-panel:{snapshot.get('league_shortcut')}:{snapshot.get('season')}:{mid}",
        })
    return rows


def _crosscheck_openligadb_history_match(*, raw_match: Mapping[str, Any], snapshot: Mapping[str, Any],
                                         api_key: str, api_base_url: str) -> dict[str, Any]:
    """Run AMD384/385 on one historical OpenLigaDB match; never infer missing verification."""
    if not api_key:
        return {"status": "NOT_RUN_API_FOOTBALL_CREDENTIAL_UNAVAILABLE",
                "release_to_engine": False, "events_complete": False, "source_ledger": []}
    if snapshot.get("source_url") == "MULTI_SEASON_HISTORICAL_RESOLUTION":
        return {"status": "NOT_RUN_MULTI_SEASON_PROVENANCE_NOT_MATCH_SPECIFIC",
                "release_to_engine": False, "events_complete": False, "source_ledger": []}
    match = dict(raw_match)
    retrieved_at = snapshot.get("retrieved_at_utc")
    if not isinstance(retrieved_at, str) or not retrieved_at.strip():
        return {"status": "NOT_RUN_OPENLIGADB_RETRIEVAL_TIMESTAMP_MISSING",
                "release_to_engine": False, "events_complete": False, "source_ledger": []}
    match["retrieved_at_utc"] = retrieved_at
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            result = crosscheck_openligadb_match(
                client, api_base_url=api_base_url, api_key=api_key,
                openligadb_match=match,
                snapshot_payload_sha256=(
                    snapshot.get("payload_sha256")
                    if snapshot.get("payload_hash_kind") == "RAW_HTTP_RESPONSE_SHA256"
                    else None
                ),
            )
    except Exception as exc:
        return {"status": "CROSSCHECK_FAILED_CLOSED", "release_to_engine": False,
                "events_complete": False, "reason_code": type(exc).__name__, "source_ledger": []}

    # The OpenLigaDB primary row is already present in the enclosing acquisition ledger.
    # Add only the independently fetched API-Football lookup and event-feed records here.
    ledger = []
    resolution = result.get("fixture_resolution") or {}
    if resolution.get("lookup_payload_sha256"):
        ledger.append({"source_id": f"api-football:fixture-lookup:openligadb-match:{match.get('match_id')}",
                       "provider": "API-Football", "origin_id": resolution.get("origin_id"),
                       "feature": "fixture_identity", "retrieved_at_utc": resolution.get("lookup_retrieved_at_utc"),
                       "payload_sha256": resolution["lookup_payload_sha256"],
                       "payload_hash_kind": "RAW_HTTP_RESPONSE_SHA256", "status": resolution.get("status")})
    if result.get("secondary_source_id") and result.get("secondary_payload_sha256"):
        ledger.append({"source_id": result["secondary_source_id"], "provider": "API-Football",
                       "origin_id": result.get("secondary_origin_id"), "feature": "goal_events",
                       "retrieved_at_utc": result.get("secondary_provider_retrieved_at_utc"),
                       "payload_sha256": result["secondary_payload_sha256"],
                       "record_sha256": result.get("secondary_record_sha256"),
                       "payload_hash_kind": "RAW_HTTP_RESPONSE_SHA256", "status": result.get("status")})
    result["source_ledger"] = ledger
    # AMD387 consumes original envelopes, not summaries or ledger hashes.
    # Preserve both providers' exact normalized evidence only on a successful
    # cross-check; failed/partial records remain diagnostics and cannot release.
    if result.get("status") == "REAL_VALID_CROSSCHECKED" and result.get("release_to_engine") is True:
        primary_envelope = result.get("primary_envelope")
        secondary_envelope = result.get("secondary_envelope")
        if isinstance(primary_envelope, Mapping) and isinstance(secondary_envelope, Mapping):
            result["amd387_envelope_pair"] = {
                "primary": dict(primary_envelope), "secondary": dict(secondary_envelope),
                "status": "REAL_VALID_CROSSCHECKED",
            }
        else:
            result["status"] = "BLOCKED_CROSSCHECK_ENVELOPES_NOT_PRESERVED"
            result["release_to_engine"] = False
            result["amd387_envelope_pair"] = None
    else:
        result["amd387_envelope_pair"] = None
    return result


def _openligadb_run(*, fixture: Mapping[str, Any], run_label: str) -> dict[str, Any]:
    league = fixture.get("league_shortcut")
    season = fixture.get("season")
    home_name, away_name = fixture.get("home_team_name"), fixture.get("away_team_name")
    if not isinstance(league, str) or not league.strip() or not isinstance(season, int):
        raise AcquisitionError("OpenLigaDB fallback requires league_shortcut and season")
    if not isinstance(home_name, str) or not home_name.strip() or not isinstance(away_name, str) or not away_name.strip():
        raise AcquisitionError("OpenLigaDB fallback requires exact home_team_name and away_team_name")
    kickoff = _utc(fixture.get("kickoff_utc")) - timedelta(minutes=10)
    # Apply the same kickoff-minus-10 UTC instant to both result selection and league context.
    # Each call obtains a fresh provider snapshot when live; verified cache replay is explicitly non-independent.
    snapshot = _fetch_openligadb_snapshot(league, season)
    resolved = resolve_team_names(snapshot, home_name, away_name)
    home_form = team_form(snapshot, resolved["home_team"]["id"], kickoff.isoformat())
    away_form = team_form(snapshot, resolved["away_team"]["id"], kickoff.isoformat())
    acquisition_id = _hash({
        "run": run_label, "source_url": snapshot["source_url"],
        "retrieved_at_utc": snapshot["retrieved_at_utc"],
    })
    league_rows = _openligadb_league_rows(snapshot, kickoff)
    selection = {
        "run1_home_all_venue": home_form["all_recent"][:5],
        "run1_away_all_venue": away_form["all_recent"][:5],
        "run2l_home_home": home_form["home_recent"][:5],
        "run2l_away_away": away_form["away_recent"][:5],
    }
    selected_keys = ("run1_home_all_venue", "run1_away_all_venue") if run_label == "RUN1" else (
        "run2l_home_home", "run2l_away_away")
    windows: dict[str, Any] = {}
    raw_match_by_id = {str(item.get("match_id")): item for item in snapshot.get("matches", [])
                       if isinstance(item, Mapping) and item.get("match_id") is not None}
    crosscheck_api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    crosscheck_api_base = os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io")
    team_for_key = {
        "run1_home_all_venue": resolved["home_team"]["id"],
        "run1_away_all_venue": resolved["away_team"]["id"],
        "run2l_home_home": resolved["home_team"]["id"],
        "run2l_away_away": resolved["away_team"]["id"],
    }
    for key in selected_keys:
        matches = []
        for row in selection[key]:
            if row.get("goals_for") is None or row.get("goals_against") is None or not row.get("opponent_id"):
                continue
            mid = str(row["match_id"])
            goal_feed = normalize_goal_events({
                "home_team_id": row.get("home_team_id"), "away_team_id": row.get("away_team_id"),
                "full_time_score": row.get("full_time_score"), "goal_events": row.get("goal_events", []),
            })
            goal_source_id = f"openligadb:{league}:{season}:match:{mid}:goal-sequence"
            goal_hash = _hash(row.get("goal_events", []))
            goal_recovery = recover_feature_until_valid(
                feature="goal_events",
                acquisition_routes=[("OpenLigaDB", "api.openligadb.de", lambda: {
                    "value": goal_feed["events"], "provider": "OpenLigaDB",
                    "source_id": goal_source_id, "origin_id": "api.openligadb.de",
                    "retrieved_at_utc": snapshot["retrieved_at_utc"],
                    "payload_sha256": snapshot.get("payload_sha256") or _hash(snapshot.get("matches", [])),
                    "record_sha256": goal_hash,
                })],
                validator=lambda value: goal_feed["complete"] is True and isinstance(value, list),
                max_rounds=1, minimum_valid_sources=2, sleeper=lambda _: None,
            )
            raw_match = raw_match_by_id.get(mid)
            if raw_match is not None:
                raw_match = dict(raw_match)
                raw_match["goal_events_source_id"] = goal_source_id
            if raw_match is None:
                goal_crosscheck = {"status": "NOT_RUN_RAW_OPENLIGADB_MATCH_NOT_FOUND",
                                   "release_to_engine": False, "events_complete": False,
                                   "source_ledger": []}
            else:
                goal_crosscheck = _crosscheck_openligadb_history_match(
                    raw_match=raw_match, snapshot=snapshot, api_key=crosscheck_api_key,
                    api_base_url=crosscheck_api_base)
            crosschecked = goal_crosscheck.get("status") == "REAL_VALID_CROSSCHECKED"
            matches.append({
                "match_id": mid, "match_utc": row["date"],
                "team_id": str(team_for_key[key]), "opponent_id": str(row["opponent_id"]),
                "venue": row["venue"], "team_is_home": row["venue"] == "home",
                "source_id": f"openligadb:{league}:{season}:match:{mid}",
                "evidence_record_id": f"{acquisition_id}:match:{mid}",
                "goals_for": int(row["goals_for"]), "goals_against": int(row["goals_against"]),
                "minutes": None, "team_stats": {}, "opponent_stats": {},
                "events": None, "events_complete": False,
                "goal_events": goal_feed["events"], "goal_sequence_complete": goal_feed["complete"],
                "goal_sequence_crosscheck": goal_crosscheck,
                "goal_sequence_recovery": {
                    "status": "REAL_VALID_CROSSCHECKED" if crosschecked else goal_recovery.status,
                    "release_to_engine": bool(crosschecked),
                    "valid_source_ids": list(dict.fromkeys(
                        list(goal_recovery.valid_source_ids) +
                        (list(goal_crosscheck.get("source_ids", [])) if crosschecked else [])
                    )),
                    "crosscheck_status": goal_crosscheck.get("status"),
                    "crosscheck_source_ledger_ids": [
                        item.get("source_id") for item in goal_crosscheck.get("source_ledger", [])
                    ],
                    "attempts": [{"provider": x.provider, "origin_id": x.origin_id,
                                  "status": x.status, "detail": x.detail,
                                  "source_id": x.source_id, "payload_sha256": x.payload_sha256}
                                 for x in goal_recovery.attempts],
                },
                "goal_events_source_id": goal_source_id, "goal_events_sha256": goal_hash,
                "lineups": None, "player_stats": None,
                "detail_status": {"statistics": "UNKNOWN_NOT_IN_OPENLIGADB",
                                  "events": "UNKNOWN_NOT_IN_OPENLIGADB_GOAL_ONLY_NOT_FULL_TIMELINE",
                                  "goal_events": goal_feed["status"],
                                  "goal_sequence_crosscheck": goal_crosscheck.get("status", "UNKNOWN"),
                                  "lineups": "UNKNOWN_NOT_IN_OPENLIGADB",
                                  "player_stats": "UNKNOWN_NOT_IN_OPENLIGADB"},
            })
        windows[key] = {
            "window": key, "acquisition_id": acquisition_id,
            "selected_provider": "OpenLigaDB",
            "snapshot_cache_status": snapshot.get("cache_status", "LIVE_SOURCE_SNAPSHOT"),
            "sample_count": len(matches), "target_count": 5,
            "sample_target_met": len(matches) >= 5,
            "status": "ACQUIRED_RESULTS_ONLY" if len(matches) >= 5 else
                      "PARTIAL_LOW_SAMPLE" if matches else "UNKNOWN_NO_VERIFIED_MATCHES",
            "matches": matches,
            "source_ledger": [{
                "source_id": f"openligadb:{run_label.lower()}:{key}:{league}:{season}",
                "provider": "OpenLigaDB", "url": snapshot["source_url"],
                "retrieved_at_utc": snapshot["retrieved_at_utc"],
                "evidence_class": "REAL_COMMUNITY_MAINTAINED_RESULTS",
                "license": snapshot.get("license", "ODbL"),
                "cache_status": snapshot.get("cache_status", "LIVE_SOURCE_SNAPSHOT"),
                "cache_path": snapshot.get("cache_path"),
                "live_fetch_error": snapshot.get("live_fetch_error"),
                "authentication": "NONE",
                "capture_eligibility": "NOT_EXACT_T10",
                "evidence_record_id": f"{acquisition_id}:snapshot",
            }] + [{
                "source_id": match["goal_events_source_id"], "provider": "OpenLigaDB",
                "origin_id": "api.openligadb.de", "url": snapshot["source_url"],
                "retrieved_at_utc": snapshot["retrieved_at_utc"],
                "payload_sha256": snapshot.get("payload_sha256") or _hash(snapshot.get("matches", [])),
                "record_sha256": match["goal_events_sha256"],
                "record_hash_kind": "NORMALIZED_GOAL_ARRAY_SHA256",
                "feature": "goal_events", "status": match["detail_status"]["goal_events"],
                "evidence_record_id": match["evidence_record_id"],
            } for match in matches] + [entry for match in matches
                                         for entry in (match.get("goal_sequence_crosscheck") or {}).get("source_ledger", [])],
        }
    return {
        "run_label": run_label, "acquisition_id": acquisition_id,
        "retrieved_at_utc": snapshot["retrieved_at_utc"],
        "cache_status": snapshot.get("cache_status", "LIVE_SOURCE_SNAPSHOT"),
        "source_url": snapshot["source_url"], "windows": windows,
        "payload_sha256": snapshot.get("payload_sha256") or _hash(snapshot.get("matches", [])),
        "payload_hash_kind": snapshot.get("payload_hash_kind", "NORMALIZED_CACHE_CONTENT_SHA256"),
        "league_rows": league_rows,
        "team_resolution": resolved,
    }


def _openligadb_fallback(*, fixture: Mapping[str, Any]) -> dict[str, Any]:
    results: dict[str, Any] = {"status": "PARTIAL", "runs": {}, "windows": {}, "errors": []}
    for run_label in ("RUN1", "RUN2L"):
        try:
            run = _openligadb_run(fixture=fixture, run_label=run_label)
            results["runs"][run_label] = run
            results["windows"].update(run["windows"])
        except Exception as exc:
            results["errors"].append({"run_label": run_label, "reason": str(exc)})
    live_run_snapshots = len(results["runs"]) == 2 and all(
        results["runs"][name].get("cache_status") == "LIVE_SOURCE_SNAPSHOT"
        for name in ("RUN1", "RUN2L"))
    results["status"] = (
        "EXECUTED" if len(results["windows"]) == 4 and live_run_snapshots else
        "EXECUTED_CACHED_NOT_INDEPENDENT" if len(results["windows"]) == 4 else
        "EXECUTED_PARTIAL" if results["windows"] else "UNAVAILABLE"
    )
    results["league_rows"] = (
        results["runs"].get("RUN1", {}).get("league_rows") or
        results["runs"].get("RUN2L", {}).get("league_rows") or []
    )
    return results


def acquire_professional_evidence_run(*, fixture: Mapping[str, Any],
                                    run_label: str,
                                    season: int | None = None,
                                    timeout_seconds: float = 20.0) -> dict[str, Any]:
    """Acquire exactly one run's two windows; never prefetch the other run.

    The production coordinator must call RUN1, complete its consumers/freeze/
    postmortem, and only then call RUN2L. This adapter has no code path that
    fetches both runs in one invocation. It is evidence acquisition only and
    never claims forecast-release eligibility.
    """
    if run_label not in {"RUN1", "RUN2L"}:
        raise AcquisitionError("run_label must be RUN1 or RUN2L")
    if not isinstance(fixture, Mapping):
        raise AcquisitionError("fixture must be a mapping")
    kickoff = _utc(fixture.get("kickoff_utc"))
    cutoff = kickoff - timedelta(minutes=10)
    home_id, away_id = fixture.get("home_team_id"), fixture.get("away_team_id")
    ids_valid = (
        isinstance(home_id, int) and not isinstance(home_id, bool) and home_id > 0
        and isinstance(away_id, int) and not isinstance(away_id, bool) and away_id > 0
        and home_id != away_id
    )
    if not 1 <= timeout_seconds <= 60:
        raise AcquisitionError("timeout_seconds must be between 1 and 60")
    window_specs = (
        (("run1_home_all_venue", home_id, None),
         ("run1_away_all_venue", away_id, None))
        if run_label == "RUN1" else
        (("run2l_home_home", home_id, "home"),
         ("run2l_away_away", away_id, "away"))
    )
    acquired: dict[str, Any] = {}
    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if api_key and ids_valid:
        base = os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io")
        with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as raw_client:
            client = _RateLimitClient(raw_client)
            for window_name, team_id, venue_filter in window_specs:
                acquired[window_name] = _acquire_window(
                    client, key=api_key, base=base, team_id=team_id,
                    cutoff=cutoff, venue_filter=venue_filter,
                    window_name=window_name, season=season)
            api_rate_limited = client.rate_limited
            api_requests_made = client.requests_made
    else:
        api_rate_limited = False
        api_requests_made = 0

    # AMD386 cross-provider goal verification is attempted on every run, not only
    # when API-Football misses the five-match sample target. OpenLigaDB remains
    # alternate evidence unless its verified sample is strictly larger.
    fallback = None
    try:
        fallback_run = _openligadb_run(fixture=fixture, run_label=run_label)
        fallback = fallback_run
        for key, candidate in fallback_run["windows"].items():
                current = acquired.get(key)
                current_count = current.get("sample_count", 0) if current else 0
                candidate_count = candidate.get("sample_count", 0)
                if current is None or candidate_count > current_count:
                    chosen = dict(candidate)
                    chosen["selected_provider"] = "OpenLigaDB"
                    chosen["selection_reason"] = "LARGER_VERIFIED_SAMPLE"
                    if current is not None:
                        chosen["alternate_provider_evidence"] = {
                            "provider": "API-Football",
                            "sample_count": current_count,
                            "acquisition_id": current.get("acquisition_id"),
                            "matches": current.get("matches", []),
                            "source_ledger": current.get("source_ledger", []),
                        }
                    acquired[key] = chosen
                elif current is not None:
                    current["alternate_provider_evidence"] = {
                        "provider": "OpenLigaDB",
                        "sample_count": candidate_count,
                        "acquisition_id": candidate.get("acquisition_id"),
                        "matches": candidate.get("matches", []),
                        "source_ledger": candidate.get("source_ledger", []),
                    }

    except Exception as exc:
        fallback = {"status": "FALLBACK_FAILED", "error": f"{type(exc).__name__}: {exc}"}

    expected_keys = [x[0] for x in window_specs]
    if set(acquired) - set(expected_keys):
        raise AcquisitionError("single-run adapter returned a foreign run window")
    counts = {key: int((acquired.get(key) or {}).get("sample_count", 0)) for key in expected_keys}
    all_targets_met = all(counts[key] >= 5 for key in expected_keys)
    run_acquisition_id = _hash({
        "run_label": run_label,
        "fixture_id": fixture.get("fixture_id"),
        "kickoff_utc": kickoff.isoformat(),
        "window_acquisition_ids": {
            key: (acquired.get(key) or {}).get("acquisition_id") for key in expected_keys
        },
        "source_hashes": {
            key: sorted({
                str(x.get("payload_sha256")) for x in
                (acquired.get(key) or {}).get("source_ledger", [])
                if x.get("payload_sha256")
            }) for key in expected_keys
        },
    })
    return {
        "contract": "58321",
        "amendment": "AMD337",
        "run_label": run_label,
        "acquisition_id": run_acquisition_id,
        "cutoff_utc": cutoff.isoformat(),
        "windows": {key: acquired.get(key, {
            "window": key, "sample_count": 0, "matches": [],
            "source_ledger": [], "status": "UNKNOWN_NO_VERIFIED_MATCHES"
        }) for key in expected_keys},
        "sample_counts": counts,
        "sample_target_met": all_targets_met,
        "status": "ACQUIRED_TARGET_MET" if all_targets_met else
                  "ACQUIRED_BUT_FORECAST_MUST_ABORT",
        "api_football_requests_made": api_requests_made,
        "api_football_rate_limited": api_rate_limited,
        "openligadb_fallback_status": (fallback or {}).get("status", "NOT_REQUIRED_OR_UNAVAILABLE"),
        "t10_capture_status": "NOT_CAPTURED_BY_HISTORICAL_ACQUISITION",
        "four_engine_execution": "NOT_EXECUTED_BY_ACQUISITION_ADAPTER",
        "prediction_release_eligible": False,
        "sequence_contract": (
            "RUN1_ONLY; caller must finish all Run1 consumers, immutable freeze and postmortem "
            "before invoking this adapter again with RUN2L"
            if run_label == "RUN1" else
            "RUN2L_ONLY; invocation is valid only after externally verified RUN1 freeze and postmortem"
        ),
    }


def acquire_professional_evidence(*, fixture: Mapping[str, Any],
                                  season: int | None = None,
                                  timeout_seconds: float = 20.0) -> dict[str, Any]:
    """Acquire independent API-Football windows, falling back to two fresh OpenLigaDB snapshots."""
    if not isinstance(fixture, Mapping):
        raise AcquisitionError("fixture must be a mapping")
    kickoff = _utc(fixture.get("kickoff_utc"))
    evidence_cutoff = kickoff - timedelta(minutes=10)
    home_id, away_id = fixture.get("home_team_id"), fixture.get("away_team_id")
    ids_valid = (
        isinstance(home_id, int) and not isinstance(home_id, bool) and home_id > 0 and
        isinstance(away_id, int) and not isinstance(away_id, bool) and away_id > 0 and home_id != away_id
    )
    if not 1 <= timeout_seconds <= 60:
        raise AcquisitionError("timeout_seconds must be between 1 and 60")
    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    started = datetime.now(timezone.utc).isoformat()
    acquired: dict[str, Any] = {}
    fallback: dict[str, Any] | None = None
    api_rate_limited = False
    api_requests_made = 0

    if api_key and ids_valid:
        base = os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io")
        with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as raw_client:
            client = _RateLimitClient(raw_client)
            acquired["run1_home_all_venue"] = _acquire_window(
                client, key=api_key, base=base, team_id=home_id, cutoff=evidence_cutoff,
                venue_filter=None, window_name="run1_home_all_venue", season=season)
            acquired["run1_away_all_venue"] = _acquire_window(
                client, key=api_key, base=base, team_id=away_id, cutoff=evidence_cutoff,
                venue_filter=None, window_name="run1_away_all_venue", season=season)
            acquired["run2l_home_home"] = _acquire_window(
                client, key=api_key, base=base, team_id=home_id, cutoff=evidence_cutoff,
                venue_filter="home", window_name="run2l_home_home", season=season)
            acquired["run2l_away_away"] = _acquire_window(
                client, key=api_key, base=base, team_id=away_id, cutoff=evidence_cutoff,
                venue_filter="away", window_name="run2l_away_away", season=season)
            api_rate_limited = client.rate_limited
            api_requests_made = client.requests_made

    needs_fallback = not acquired or any(v.get("sample_count", 0) < 5 for v in acquired.values())
    if needs_fallback:
        try:
            fallback = _openligadb_fallback(fixture=fixture)
            for key, fallback_window in fallback["windows"].items():
                current = acquired.get(key)
                current_count = current.get("sample_count", 0) if current else 0
                fallback_count = fallback_window.get("sample_count", 0)
                # Never blend duplicate/ambiguous match IDs across providers. Choose
                # the provider window with the larger verified sample; API-Football
                # wins ties because it may carry richer event/player enrichment.
                if current is None or fallback_count > current_count:
                    chosen = dict(fallback_window)
                    chosen["selected_provider"] = "OpenLigaDB"
                    chosen["selection_reason"] = "LARGER_VERIFIED_SAMPLE"
                    if current is not None:
                        chosen["alternate_provider_evidence"] = {
                            "provider": "API-Football",
                            "sample_count": current_count,
                            "acquisition_id": current.get("acquisition_id"),
                            "matches": current.get("matches", []),
                            "source_ledger": current.get("source_ledger", []),
                            "status": current.get("status"),
                        }
                    acquired[key] = chosen
                elif current is not None and current_count < 5:
                    current["fallback_alternative_sample_count"] = fallback_count
                    current["fallback_alternative_acquisition_id"] = fallback_window.get("acquisition_id")
                    current["alternate_provider_evidence"] = {
                        "provider": "OpenLigaDB",
                        "sample_count": fallback_count,
                        "acquisition_id": fallback_window.get("acquisition_id"),
                        "matches": fallback_window.get("matches", []),
                        "source_ledger": fallback_window.get("source_ledger", []),
                        "status": fallback_window.get("status"),
                    }
                    current["selected_provider"] = "API-Football"
                    current["selection_reason"] = "RICHER_OR_EQUAL_PROVIDER_WINDOW"
        except Exception as exc:
            fallback = {"status": "UNAVAILABLE", "errors": [{"reason": str(exc)}], "windows": {}}

    # Team identities are provider-native. For a results-only fallback, resolve them from
    # the league snapshot that was independently acquired for each run.
    home_resolved = next((w.get("team_id") for k, w in acquired.items()
                          if k in {"run1_home_all_venue", "run2l_home_home"} and w.get("team_id") is not None), home_id)
    away_resolved = next((w.get("team_id") for k, w in acquired.items()
                          if k in {"run1_away_all_venue", "run2l_away_away"} and w.get("team_id") is not None), away_id)
    if fallback and fallback.get("runs"):
        for run in fallback["runs"].values():
            resolution = run.get("team_resolution") or {}
            home_resolved = (resolution.get("home_team") or {}).get("id", home_resolved)
            away_resolved = (resolution.get("away_team") or {}).get("id", away_resolved)
    if home_resolved is None or away_resolved is None:
        return {
            "contract": "58321", "amendment": "AMD294",
            "status": "NO_PROVIDER_IDENTITY_OR_HISTORY",
            "required_inputs": ["home_team_id/away_team_id for API-Football or exact team names + league_shortcut + season for OpenLigaDB"],
            "windows": acquired, "fallback": fallback, "release_eligible": False,
        }

    league_rows = fallback.get("league_rows", []) if fallback else []
    league_snapshot_meta = None
    if fallback and fallback.get("runs"):
        run_snapshot = fallback["runs"].get("RUN1") or fallback["runs"].get("RUN2L") or {}
        if run_snapshot.get("source_url"):
            league_snapshot_meta = {
                "provider": "OpenLigaDB", "source_url": run_snapshot["source_url"],
                "retrieved_at_utc": run_snapshot["retrieved_at_utc"],
                "payload_sha256": run_snapshot.get("payload_sha256") or _hash(run_snapshot.get("matches", [])),
                "payload_hash_kind": run_snapshot.get("payload_hash_kind", "NORMALIZED_CACHE_CONTENT_SHA256"),
                "license": "ODbL",
                "cache_status": run_snapshot.get("cache_status"),
                "cache_path": run_snapshot.get("cache_path"),
                "live_fetch_error": run_snapshot.get("live_fetch_error"),
            }
    if not league_rows and isinstance(fixture.get("league_shortcut"), str) and isinstance(fixture.get("season"), int):
        try:
            league_snapshot = _fetch_openligadb_snapshot(fixture["league_shortcut"], fixture["season"])
            league_rows = _openligadb_league_rows(league_snapshot, evidence_cutoff)
            league_snapshot_meta = {
                "provider": "OpenLigaDB", "source_url": league_snapshot["source_url"],
                "retrieved_at_utc": league_snapshot["retrieved_at_utc"],
                "payload_sha256": league_snapshot.get("payload_sha256") or _hash(league_snapshot.get("matches", [])),
                "payload_hash_kind": league_snapshot.get("payload_hash_kind", "NORMALIZED_CACHE_CONTENT_SHA256"),
                "license": league_snapshot.get("license", "ODbL"),
                "cache_status": league_snapshot.get("cache_status"),
                "cache_path": league_snapshot.get("cache_path"),
                "live_fetch_error": league_snapshot.get("live_fetch_error"),
            }
        except Exception as exc:
            league_snapshot_meta = {"status": "UNAVAILABLE", "reason": str(exc)}
    windows = {key: value.get("matches", []) for key, value in acquired.items()}
    normalized_fixture = {
        "fixture_id": str(fixture.get("fixture_id") or f"{home_resolved}-{away_resolved}-{kickoff.isoformat()}"),
        "kickoff_utc": kickoff.isoformat(),
        "evidence_cutoff_utc": evidence_cutoff.isoformat(),
        "home_team_id": str(home_resolved), "away_team_id": str(away_resolved),
    }
    features = build_evidence_brain(fixture=normalized_fixture, windows=windows, league_rows=league_rows)
    all_met = all(acquired.get(key, {}).get("sample_count", 0) >= 5 for key in WINDOWS)
    any_rows = any(acquired.get(key, {}).get("sample_count", 0) for key in WINDOWS)
    ledger = [entry for value in acquired.values() for entry in value.get("source_ledger", [])]
    api_windows_independent = (
        all(acquired.get(k, {}).get("selected_provider") == "API-Football" for k in WINDOWS)
        and len({acquired.get(k, {}).get("acquisition_id") for k in WINDOWS}) == 4
    )
    fallback_windows_independent = bool(
        fallback and len(fallback.get("runs", {})) == 2 and all(
            fallback["runs"][name].get("cache_status") == "LIVE_SOURCE_SNAPSHOT"
            for name in ("RUN1", "RUN2L"))
    )
    independence_verified = api_windows_independent or fallback_windows_independent
    if league_snapshot_meta and league_snapshot_meta.get("source_url"):
        ledger.append({
            "source_id": f"openligadb:league-panel:{fixture.get('league_shortcut')}:{fixture.get('season')}",
            "provider": "OpenLigaDB", "url": league_snapshot_meta["source_url"],
            "retrieved_at_utc": league_snapshot_meta["retrieved_at_utc"],
            "payload_sha256": league_snapshot_meta["payload_sha256"],
            "license": league_snapshot_meta["license"],
            "cache_status": league_snapshot_meta.get("cache_status"),
            "cache_path": league_snapshot_meta.get("cache_path"),
            "live_fetch_error": league_snapshot_meta.get("live_fetch_error"),
        })
    return {
        "contract": "58321", "amendment": "AMD294",
        "module": "FOUR_WINDOW_INDEPENDENT_PROVIDER_ACQUISITION",
        "status": "EXECUTED" if all_met and independence_verified else "EXECUTED_PARTIAL" if any_rows else "NO_VERIFIED_HISTORY",
        "started_at_utc": started, "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "fixture": normalized_fixture, "windows": acquired,
        "source_ledger": ledger, "fallback": fallback,
        "api_football_rate_limit_detected": api_rate_limited,
        "api_football_requests_made": api_requests_made,
        "api_football_request_cost_status": "HIGH_COST_NEAR_FREE_DAILY_LIMIT" if api_requests_made >= 80 else "WITHIN_CONFIGURED_DEEP_PASS_RANGE",
        "league_context": {
            "status": "VERIFIED_DERIVED_PRE_CUTOFF_RESULTS_PANEL" if league_rows else "UNKNOWN_NO_LEAGUE_PANEL",
            "rows_used": len(league_rows), "snapshot": league_snapshot_meta,
            "method": "Current league-season pre-kickoff points-per-match and goal-difference-per-match; descriptive proxy only.",
        },
        "features": features,
        "run_independence": {
            "status": (
                "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED"
                if api_windows_independent
                else "TWO_FRESH_OPENLIGADB_RUN_SNAPSHOTS_VERIFIED"
                if fallback_windows_independent
                else "CACHED_OR_MIXED_PROVIDER_WINDOWS_NOT_PROVEN_INDEPENDENT"
            ),
            "acquisition_ids": {key: value.get("acquisition_id") for key, value in acquired.items()},
            "selected_providers": {key: value.get("selected_provider") for key, value in acquired.items()},
            "run1_run2l_overlap_allowed": True,
            "run2l_not_derived_from_run1": independence_verified,
            "fallback_run_snapshots_separate": fallback_windows_independent,
            "cached_snapshot_replay_used": bool(fallback and any(
                run.get("cache_status") == "CACHED_HISTORICAL_SNAPSHOT_NOT_T10"
                for run in fallback.get("runs", {}).values())),
        },
        "coverage": {
            "historical_results": "API_FOOTBALL_AND_OR_OPENLIGADB_WHERE_AVAILABLE",
            "match_statistics": "API_FOOTBALL_WHERE_RETURNED; OPENLIGADB_RESULTS_ONLY",
            "event_timelines": "API_FOOTBALL_WHERE_GOAL_SEQUENCE_RECONCILES",
            "lineups_and_bench": "API_FOOTBALL_WHERE_RETURNED",
            "player_match_minutes_and_contributions": "API_FOOTBALL_WHERE_RETURNED",
            "xg_big_chances_pressing_box_entries": "UNKNOWN_IF_NOT_IN_PROVIDER_RESPONSE",
            "player_minutes_fatigue_and_injuries": "MATCH_PLAYER_MINUTES_ONLY; FATIGUE_AND_INJURIES_NOT_INFERRED",
            "coach_tenure_and_tactical_regime": "UNKNOWN_REQUIRES_DATED_COACH_HISTORY",
            "league_strength_and_opponent_quality": "PRE_CUTOFF_OPENLIGADB_PPM_AND_GOAL_DIFFERENCE_PROXY_WHEN_AVAILABLE; NOT_FITTED_ELO_OR_SPI",
            "stadium_local_t10": "NOT_CAPTURED",
        },
        "consumer_contract": {
            "raw_to_normalized_features": "EXECUTED",
            "four_engine_numeric_consumption": "NOT_EXECUTED",
            "chronological_calibration": "NOT_EXECUTED",
            "prediction_release": "BLOCKED_PENDING_CONSUMER_AND_CALIBRATION",
        },
        "provider_policy": "API_FOOTBALL_KEY_OPTIONAL_IF_OPENLIGADB_IDENTITIES_ARE_PROVIDED; FREE_PUBLIC_FALLBACK; QUOTAS_RESPECTED; MISSING_FIELDS_UNKNOWN",
        "release_eligible": False,
    }
