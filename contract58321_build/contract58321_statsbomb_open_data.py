"""Free historical event/lineup adapter for StatsBomb Open Data.

This source is a selective historical dataset, not a live fixture feed. It must
never be used to claim current lineups, T-10 eligibility or universal competition
coverage. Attribution and StatsBomb terms are retained in every output.
"""
from __future__ import annotations

import json
import re
import hashlib
import urllib.error
import urllib.request
import time
from datetime import datetime, timezone
from typing import Any

BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"
ATTRIBUTION = "StatsBomb Open Data (Hudl); cite StatsBomb and follow its published terms when sharing analysis."


class StatsBombOpenDataError(RuntimeError):
    pass


def _get_json(path: str, timeout: int = 30, max_attempts: int = 3) -> dict | list:
    """Fetch exact source bytes with bounded retry for transient upstream failures."""
    if not isinstance(max_attempts, int) or not 1 <= max_attempts <= 5:
        raise ValueError("max_attempts must be between 1 and 5")
    url = f"{BASE}/{path.lstrip('/')}"
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "Contract58321-OpenData-Adapter/1.0"})
    retryable = {429, 500, 502, 503, 504}
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise StatsBombOpenDataError(f"StatsBomb Open Data HTTP {response.status}: {path}")
                raw = response.read()
                retrieved_at = datetime.now(timezone.utc).isoformat()
                payload = json.loads(raw.decode("utf-8"))
            return {"payload": payload, "source": {
                "source_id": f"statsbomb:{path}", "url": url, "retrieved_at_utc": retrieved_at,
                "payload_sha256": hashlib.sha256(raw).hexdigest(),
                "provider": "StatsBomb Open Data (Hudl)", "scope": "historical events/lineups/match metadata",
                "attempt_count": attempt, "attribution": ATTRIBUTION}}
        except urllib.error.HTTPError as exc:
            if exc.code in retryable and attempt < max_attempts:
                time.sleep(0.25 * (2 ** (attempt - 1)))
                continue
            raise StatsBombOpenDataError(f"StatsBomb Open Data HTTP {exc.code}: {path} (attempts={attempt})") from exc
        except urllib.error.URLError as exc:
            if attempt < max_attempts:
                time.sleep(0.25 * (2 ** (attempt - 1)))
                continue
            raise StatsBombOpenDataError(f"StatsBomb Open Data network error for {path}: {exc.reason} (attempts={attempt})") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StatsBombOpenDataError(f"StatsBomb Open Data invalid JSON: {path}") from exc
    raise StatsBombOpenDataError(f"StatsBomb Open Data retries exhausted: {path}")

def _norm(value: str) -> str:
    return " ".join(str(value).casefold().split())


def fetch_competitions() -> dict:
    result = _get_json("competitions.json")
    rows = result["payload"]
    if not isinstance(rows, list):
        raise StatsBombOpenDataError("competitions.json must contain a list")
    return {"competitions": rows, "source": result["source"],
            "status": "REAL_PROVIDER_DATA_HISTORICAL_ONLY", "attribution": ATTRIBUTION}


def fetch_season_matches(competition_id: int, season_id: int) -> dict:
    if not isinstance(competition_id, int) or competition_id < 1:
        raise ValueError("competition_id must be positive")
    if not isinstance(season_id, int) or season_id < 1:
        raise ValueError("season_id must be positive")
    path = f"matches/{competition_id}/{season_id}.json"
    result = _get_json(path)
    rows = result["payload"]
    if not isinstance(rows, list):
        raise StatsBombOpenDataError(f"{path} must contain a list")
    return {"matches": rows, "source": result["source"],
            "status": "REAL_PROVIDER_DATA_HISTORICAL_ONLY", "attribution": ATTRIBUTION}


def resolve_historical_fixture(matches: list[dict[str, Any]], home_name: str,
                               away_name: str, match_date: str | None = None) -> dict:
    """Resolve one exact historical home/away pairing; ambiguous matches fail closed."""
    if not home_name or not away_name:
        raise ValueError("home_name and away_name are required")
    candidates = []
    for row in matches:
        home = row.get("home_team") or {}
        away = row.get("away_team") or {}
        if _norm(home.get("home_team_name", "")) != _norm(home_name):
            continue
        if _norm(away.get("away_team_name", "")) != _norm(away_name):
            continue
        if match_date and row.get("match_date") != match_date:
            continue
        candidates.append(row)
    if len(candidates) != 1:
        raise StatsBombOpenDataError(
            f"historical fixture does not uniquely match exact home/away/date; matches={len(candidates)}")
    return candidates[0]


def _clock_seconds(value: str | None, fallback: int | None) -> int | None:
    if not value:
        return fallback
    match = re.fullmatch(r"(\d+):(\d{2})(?:\.\d+)?", str(value))
    if not match:
        raise StatsBombOpenDataError(f"invalid StatsBomb position clock: {value}")
    return int(match.group(1)) * 60 + int(match.group(2))


def _event_name(event: dict) -> str:
    return str((event.get("type") or {}).get("name") or "UNKNOWN")


def _team_id(event: dict) -> int | None:
    value = (event.get("team") or {}).get("id")
    return value if isinstance(value, int) else None


def extract_match_features(match: dict, events: list[dict], lineups: list[dict],
                           *, event_source: dict | None = None,
                           lineup_source: dict | None = None) -> dict:
    """Derive auditable team/player event and lineup features from a historical match."""
    if not isinstance(events, list) or not isinstance(lineups, list):
        raise ValueError("events and lineups must be lists")
    home = match.get("home_team") or {}
    away = match.get("away_team") or {}
    home_id, away_id = home.get("home_team_id"), away.get("away_team_id")
    if not isinstance(home_id, int) or not isinstance(away_id, int):
        raise StatsBombOpenDataError("match lacks stable home/away team IDs")
    team_rows = {
        home_id: {"team_id": home_id, "team": home.get("home_team_name"), "shots": 0, "xg": 0.0, "xg_observed_shots": 0,
                  "shot_event_goals": 0, "passes": 0, "completed_passes": 0, "crosses": 0,
                  "pressures": 0, "interceptions": 0, "clearances": 0, "recoveries": 0,
                  "duels": 0, "cards": 0},
        away_id: {"team_id": away_id, "team": away.get("away_team_name"), "shots": 0, "xg": 0.0,
                  "xg_observed_shots": 0, "shot_event_goals": 0, "passes": 0, "completed_passes": 0, "crosses": 0,
                  "pressures": 0, "interceptions": 0, "clearances": 0, "recoveries": 0,
                  "duels": 0, "cards": 0},
    }
    player_rows: dict[tuple[int, int], dict] = {}
    event_counts = {}
    tactical_shape_events = []
    max_elapsed_seconds = 0
    observed_match_end_seconds = None

    def player_row(team_id: int, player: dict | None) -> dict | None:
        if not player or not isinstance(player.get("id"), int):
            return None
        key = (team_id, player["id"])
        if key not in player_rows:
            player_rows[key] = {"team_id": team_id, "player_id": player["id"],
                                "player": player.get("name"), "shots": 0, "xg": 0.0, "xg_observed_shots": 0,
                                "shot_event_goals": 0, "passes": 0, "completed_passes": 0,
                                "pressures": 0, "interceptions": 0, "duels": 0,
                                "card_events": 0, "event_count": 0}
        return player_rows[key]

    for event in events:
        kind = _event_name(event)
        event_counts[kind] = event_counts.get(kind, 0) + 1
        minute = event.get("minute")
        second = event.get("second", 0)
        if isinstance(minute, int) and isinstance(second, (int, float)):
            elapsed = minute * 60 + int(second)
            max_elapsed_seconds = max(max_elapsed_seconds, elapsed)
            if kind in {"Half End", "Match End", "Full Time"}:
                observed_match_end_seconds = max(observed_match_end_seconds or 0, elapsed)
        tid = _team_id(event)
        tactics = event.get("tactics") or {}
        formation = tactics.get("formation")
        if tid in team_rows and formation is not None:
            tactical_shape_events.append({
                "team_id": tid, "team": team_rows[tid]["team"],
                "minute": minute, "second": second, "formation": formation,
                "lineup_roles": [
                    {"player_id": (row.get("player") or {}).get("id"),
                     "player": (row.get("player") or {}).get("name"),
                     "position": (row.get("position") or {}).get("name"),
                     "jersey_number": row.get("jersey_number")}
                    for row in tactics.get("lineup", [])
                ],
                "event_type": kind,
            })
        if tid not in team_rows:
            continue
        team = team_rows[tid]
        player = player_row(tid, event.get("player"))
        if player is not None:
            player["event_count"] += 1
        if kind == "Shot":
            shot = event.get("shot") or {}
            xg = shot.get("statsbomb_xg")
            team["shots"] += 1
            if isinstance(xg, (int, float)):
                team["xg"] += float(xg)
                team["xg_observed_shots"] += 1
            outcome = (shot.get("outcome") or {}).get("name")
            if outcome == "Goal":
                team["shot_event_goals"] += 1
            if player is not None:
                player["shots"] += 1
                if isinstance(xg, (int, float)):
                    player["xg"] += float(xg)
                    player["xg_observed_shots"] += 1
                if outcome == "Goal":
                    player["shot_event_goals"] += 1
        elif kind == "Pass":
            pas = event.get("pass") or {}
            team["passes"] += 1
            if not pas.get("outcome"):
                team["completed_passes"] += 1
            if pas.get("cross") is True:
                team["crosses"] += 1
            if player is not None:
                player["passes"] += 1
                if not pas.get("outcome"):
                    player["completed_passes"] += 1
        elif kind == "Pressure":
            team["pressures"] += 1
            if player is not None: player["pressures"] += 1
        elif kind == "Interception":
            team["interceptions"] += 1
            if player is not None: player["interceptions"] += 1
        elif kind == "Clearance":
            team["clearances"] += 1
        elif kind == "Ball Recovery":
            team["recoveries"] += 1
        elif kind == "Duel":
            team["duels"] += 1
            if player is not None: player["duels"] += 1
        elif kind == "Foul Committed":
            foul = event.get("foul_committed") or {}
            if foul.get("card"):
                team["cards"] += 1
                if player is not None: player["card_events"] += 1

    match_end_seconds = observed_match_end_seconds
    team_lineups = {}
    all_players = []
    for lineup in lineups:
        tid = lineup.get("team_id")
        if tid not in team_rows:
            continue
        team_players = []
        for p in lineup.get("lineup", []):
            positions = p.get("positions") or []
            card_rows = p.get("cards", []) or []
            dismissal_cards = [card for card in card_rows
                               if card.get("card_type") in {"Second Yellow", "Red Card"}]
            dismissal_time_seconds = None
            dismissal_time_unresolved = False
            if dismissal_cards:
                parsed_times = [_clock_seconds(card.get("time"), None) for card in dismissal_cards]
                parsed_times = [value for value in parsed_times if value is not None]
                if parsed_times:
                    dismissal_time_seconds = min(parsed_times)
                else:
                    dismissal_time_unresolved = True
            intervals = []
            unresolved_interval_timing = False
            unknown_position_start = False
            unknown_match_end = False
            invalid_position_interval = False
            for position in positions:
                start = _clock_seconds(position.get("from"), None)
                end = _clock_seconds(position.get("to"), match_end_seconds)
                if start is None or end is None:
                    unresolved_interval_timing = True
                    unknown_position_start = unknown_position_start or start is None
                    unknown_match_end = unknown_match_end or end is None
                    intervals.append({"start_seconds": start, "end_seconds": end,
                                      "position": position.get("position"),
                                      "start_reason": position.get("start_reason"),
                                      "end_reason": position.get("end_reason")})
                elif end >= start:
                    intervals.append({"start_seconds": start, "end_seconds": end,
                                      "position": position.get("position"),
                                      "start_reason": position.get("start_reason"),
                                      "end_reason": position.get("end_reason")})
                else:
                    unresolved_interval_timing = True
                    invalid_position_interval = True
            dismissal_interval_conflict = False
            dismissal_cap_applied = False
            if dismissal_time_seconds is not None:
                for interval in intervals:
                    if interval["start_seconds"] is not None and interval["start_seconds"] > dismissal_time_seconds:
                        dismissal_interval_conflict = True
                    if interval["end_seconds"] is not None and interval["end_seconds"] > dismissal_time_seconds:
                        dismissal_interval_conflict = True
                    if interval["end_seconds"] is None and interval["start_seconds"] is not None and interval["start_seconds"] <= dismissal_time_seconds:
                        interval["end_seconds"] = dismissal_time_seconds
                        dismissal_cap_applied = True
            unknown_position_start = any(x["start_seconds"] is None for x in intervals)
            unknown_match_end = any(x["end_seconds"] is None for x in intervals)
            invalid_position_interval = any(
                x["start_seconds"] is not None and x["end_seconds"] is not None and
                x["end_seconds"] < x["start_seconds"] for x in intervals)
            unresolved_interval_timing = unknown_position_start or unknown_match_end or invalid_position_interval
            known_minutes = sum(x["end_seconds"] - x["start_seconds"] for x in intervals
                                if x["start_seconds"] is not None and x["end_seconds"] is not None) / 60.0
            minutes = None if (not intervals or unresolved_interval_timing or
                               dismissal_interval_conflict or dismissal_time_unresolved) else known_minutes
            started = None if not intervals else any(x["start_reason"] == "Starting XI" for x in intervals)
            substitute_used = any(str(x["start_reason"] or "").startswith("Substitution - On") for x in intervals)
            substitution_on = [x["start_seconds"] for x in intervals
                               if x["start_seconds"] is not None and
                               str(x["start_reason"] or "").startswith("Substitution - On")]
            substitution_off = [x["end_seconds"] for x in intervals
                                if x["end_seconds"] is not None and
                                str(x["end_reason"] or "").startswith("Substitution - Off")]
            bench_status = ("DISMISSED" if dismissal_cards else
                            "NO_POSITION_INTERVALS_REPORTED" if not intervals else
                            "STARTER" if started else "SUBSTITUTE_USED" if substitute_used else
                            "ROLE_DATA_UNRESOLVED")
            player = {"team_id": tid, "team": lineup.get("team_name"),
                      "player_id": p.get("player_id"), "player": p.get("player_name"),
                      "nickname": p.get("player_nickname"), "jersey_number": p.get("jersey_number"),
                      "started": started, "bench_status": bench_status,
                      "substitution_on_seconds": substitution_on,
                      "substitution_off_seconds": substitution_off,
                      "dismissed": bool(dismissal_cards),
                      "dismissal_time_seconds": dismissal_time_seconds,
                      "minutes_capped_at_dismissal": dismissal_cap_applied,
                      "minutes_derived": round(minutes, 2) if minutes is not None else None,
                      "minutes_status": ("DISMISSAL_TIME_UNKNOWN" if dismissal_time_unresolved else
                                         "CONFLICTING_POST_DISMISSAL_POSITION_INTERVALS" if dismissal_interval_conflict else
                                         "NO_POSITION_INTERVALS_REPORTED" if not intervals else
                                         "UNKNOWN_POSITION_START" if unknown_position_start else
                                         "UNKNOWN_MATCH_END_TIME" if unknown_match_end else
                                         "INVALID_POSITION_INTERVAL_ORDER" if invalid_position_interval else
                                         "DERIVED_WITH_DISMISSAL_CAP" if dismissal_cap_applied else
                                         "DERIVED_FROM_POSITION_INTERVALS"),
                      "positions": intervals, "cards": card_rows}
            event_player = player_rows.get((tid, p.get("player_id")), {})
            player.update({k: event_player.get(k, 0 if events else None) for k in
                           ("shots", "xg", "xg_observed_shots", "shot_event_goals", "passes", "completed_passes",
                            "pressures", "interceptions", "duels", "card_events", "event_count")})
            if player.get("xg_observed_shots", 0) == 0:
                player["xg"] = None
            team_players.append(player)
            all_players.append(player)
        team_lineups[tid] = team_players

    for team in team_rows.values():
        if team["xg_observed_shots"] == 0:
            team["xg"] = None
        if not events:
            for field in ("shots", "xg_observed_shots", "shot_event_goals", "passes",
                          "completed_passes", "crosses", "pressures", "interceptions",
                          "clearances", "recoveries", "duels", "cards"):
                team[field] = None

    return {
        "provider": "StatsBomb Open Data (Hudl)",
        "attribution": ATTRIBUTION,
        "terms_notice": "StatsBomb attribution and published terms apply; repository license metadata is not SPDX-standard; raw data redistribution is not assumed authorized.",
        "historical_only": True,
        "status": "EXECUTED_HISTORICAL_EVENT_AND_LINEUP_FEATURES",
        "fixture": {
            "match_id": match.get("match_id"), "match_date": match.get("match_date"),
            "kick_off_local_unzoned": match.get("kick_off"),
            "home_team": home.get("home_team_name"), "away_team": away.get("away_team_name"),
            "home_team_id": home_id, "away_team_id": away_id,
            "home_manager": home.get("managers", []), "away_manager": away.get("managers", []),
            "stadium": (match.get("stadium") or {}).get("name"),
            "competition": (match.get("competition") or {}).get("competition_name"),
            "season": (match.get("season") or {}).get("season_name"),
            "match_week": match.get("match_week"),
            "final_score_from_match_record": {"home": match.get("home_score"), "away": match.get("away_score")},
            "match_data_last_updated_raw": match.get("last_updated"),
            "match_360_last_updated_raw": match.get("last_updated_360"),
        },
        "team_features": {str(k): v for k, v in team_rows.items()},
        "player_features": all_players,
        "lineups_by_team": {str(k): v for k, v in team_lineups.items()},
        "event_type_counts": event_counts,
        "tactical_shape_events": tactical_shape_events,
        "event_coverage_status": "OBSERVED_EVENT_ROWS_COMPLETENESS_NOT_VERIFIED" if events else "UNKNOWN_NO_EVENT_ROWS",
        "match_end_seconds_observed": match_end_seconds,
        "max_event_seconds_observed": max_elapsed_seconds if max_elapsed_seconds > 0 else None,
        "sources": [x for x in (event_source, lineup_source) if x],
        "limitations": [
            "Historical dataset only; never use as a current or probable lineup for a future fixture",
            "Kick-off field has no timezone in the match record and is not T-10 evidence",
            "Selective competition/season coverage; absence means UNKNOWN, not zero",
            "Player minutes are derived by summing published position intervals",
            "No direct coach tactical regime, current availability or injury status",
            "xG and event metrics are provider-defined; preserve their original definitions",
        ],
        "billing_policy": "FREE_PUBLIC_DATA_NO_PAID_API",
    }


def fetch_historical_match_bundle(competition_id: int, season_id: int,
                                  home_name: str, away_name: str,
                                  match_date: str | None = None) -> dict:
    """Fetch one exact historical match and its event/lineup JSON without downloading the repository."""
    season = fetch_season_matches(competition_id, season_id)
    match = resolve_historical_fixture(season["matches"], home_name, away_name, match_date)
    match_id = match.get("match_id")
    if not isinstance(match_id, int):
        raise StatsBombOpenDataError("resolved historical fixture lacks match_id")
    event_result = _get_json(f"events/{match_id}.json")
    lineup_result = _get_json(f"lineups/{match_id}.json")
    features = extract_match_features(match, event_result["payload"], lineup_result["payload"],
                                      event_source=event_result["source"],
                                      lineup_source=lineup_result["source"])
    features["sources"].insert(0, season["source"])
    features["season_catalogue_status"] = season["status"]
    return features
