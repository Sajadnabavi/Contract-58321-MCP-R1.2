"""AMD293 evidence brain: provenance-first football match analysis.

This module transforms normalized, source-backed match rows into auditable
process, opponent-context, venue, recency and score-state diagnostics.
It is deliberately diagnostic-only until chronological calibration qualifies
coefficients and explicit downstream engine consumers.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from statistics import mean
from typing import Any, Mapping, Sequence

WINDOWS = ("run1_home_all_venue", "run1_away_all_venue",
           "run2l_home_home", "run2l_away_away")
COUNT_METRICS = (
    "shots", "shots_on_target", "big_chances", "box_entries",
    "touches_box", "key_passes", "crosses", "progressive_passes",
    "pressures", "high_turnovers", "tackles", "interceptions",
    "blocks", "clearances", "recoveries", "set_piece_shots",
    "counterattacks", "offsides", "fouls", "corners",
    "shots_inside_box", "shots_outside_box", "big_chances_created",
    "saves", "passes", "accurate_passes", "accurate_crosses",
    "dribbles", "dribbles_successful", "duels", "duels_won",
    "aerial_duels_won", "ground_duels_won", "long_balls",
    "accurate_long_balls", "through_balls", "passes_final_third",
)
FLOAT_METRICS = ("xg",)
RATE_METRICS = ("possession_pct", "pass_accuracy_pct", "duel_win_pct")


class EvidenceBrainError(ValueError):
    pass


def _dt(value: Any) -> datetime:
    if not isinstance(value, str):
        raise EvidenceBrainError("match_utc must be timezone-aware ISO-8601")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvidenceBrainError("invalid match_utc") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise EvidenceBrainError("naive timestamps are prohibited")
    return dt.astimezone(timezone.utc)


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(raw.encode()).hexdigest()


def _number(value: Any, name: str, *, low: float = 0,
            high: float | None = None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvidenceBrainError(f"{name} must be numeric or null")
    value = float(value)
    if not math.isfinite(value) or value < low or (high is not None and value > high):
        raise EvidenceBrainError(f"{name} outside valid range")
    return value


def _validate_match(row: Mapping[str, Any], cutoff: datetime) -> None:
    required = ("match_id", "match_utc", "team_id", "opponent_id",
                "source_id", "evidence_record_id", "goals_for", "goals_against")
    missing = [k for k in required if row.get(k) is None or row.get(k) == ""]
    if missing:
        raise EvidenceBrainError(f"missing required match fields: {','.join(missing)}")
    if _dt(row["match_utc"]) >= cutoff:
        raise EvidenceBrainError("post-cutoff or kickoff-time match leakage")
    if row["team_id"] == row["opponent_id"]:
        raise EvidenceBrainError("team_id and opponent_id must differ")
    for key in ("goals_for", "goals_against"):
        value = row[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise EvidenceBrainError(f"{key} must be a non-negative integer")
    if row.get("minutes") is not None:
        _number(row["minutes"], "minutes", low=1, high=130)
    stats = row.get("team_stats")
    opp_stats = row.get("opponent_stats")
    if stats is not None and not isinstance(stats, Mapping):
        raise EvidenceBrainError("team_stats must be an object or null")
    if opp_stats is not None and not isinstance(opp_stats, Mapping):
        raise EvidenceBrainError("opponent_stats must be an object or null")
    for side_stats in (stats or {}, opp_stats or {}):
        for metric in COUNT_METRICS:
            _number(side_stats.get(metric), metric)
        if side_stats.get("shots") is not None and side_stats.get("shots_on_target") is not None and side_stats["shots_on_target"] > side_stats["shots"]:
            raise EvidenceBrainError("shots_on_target cannot exceed shots")
        for metric in FLOAT_METRICS:
            _number(side_stats.get(metric), metric)
        for metric in RATE_METRICS:
            _number(side_stats.get(metric), metric, high=100)


def _opponent_strength(league_rows: Sequence[Mapping[str, Any]],
                       cutoff: datetime) -> dict[str, dict[str, float]]:
    """Pre-cutoff points-per-match and goal-difference rates; no future leakage."""
    table: dict[str, dict[str, float]] = {}
    for row in league_rows:
        if not isinstance(row, Mapping):
            raise EvidenceBrainError("league_rows must contain objects")
        if _dt(row["match_utc"]) >= cutoff:
            continue
        hid, aid = str(row["home_team_id"]), str(row["away_team_id"])
        hg, ag = row.get("home_goals"), row.get("away_goals")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (hg, ag)):
            raise EvidenceBrainError("league score rows must contain verified integer goals")
        for tid in (hid, aid):
            table.setdefault(tid, {"matches": 0.0, "points": 0.0, "gd": 0.0, "source_ids": []})
        source_id = row.get("source_id")
        if source_id:
            table[hid]["source_ids"].append(str(source_id))
            table[aid]["source_ids"].append(str(source_id))
        table[hid]["matches"] += 1
        table[aid]["matches"] += 1
        table[hid]["gd"] += hg - ag
        table[aid]["gd"] += ag - hg
        if hg > ag:
            table[hid]["points"] += 3
        elif ag > hg:
            table[aid]["points"] += 3
        else:
            table[hid]["points"] += 1
            table[aid]["points"] += 1
    return {tid: {"matches": v["matches"],
                  "points_per_match": v["points"] / v["matches"],
                  "goal_difference_per_match": v["gd"] / v["matches"],
                  "source_ids": sorted(set(v["source_ids"]))}
            for tid, v in table.items() if v["matches"]}


def _state_metrics(row: Mapping[str, Any]) -> dict[str, Any]:
    events = row.get("events")
    if row.get("events_complete") is not True:
        return {"status": "UNKNOWN_EVENT_TIMELINE_NOT_VERIFIED_COMPLETE", "metrics": None}
    if not isinstance(events, list):
        raise EvidenceBrainError("events_complete requires an event list")
    prev = (0, 0)
    lead_minutes = level_minutes = trailing_minutes = 0.0
    goals_for_level = goals_for_trailing = goals_against_leading = 0
    equalizer_events = lead_changes = 0
    substitutions_for = substitutions_against = 0
    late_substitutions_for = late_substitutions_against = 0
    red_cards_for = red_cards_against = 0
    last_minute = 0.0
    ordered = sorted(events, key=lambda e: float(e.get("minute", -1)))
    for event in ordered:
        if not isinstance(event, Mapping):
            raise EvidenceBrainError("event entries must be objects")
        minute = _number(event.get("minute"), "event.minute", high=130)
        if minute is None or minute < last_minute:
            raise EvidenceBrainError("event minutes must be present and nondecreasing")
        h, a = event.get("score_home"), event.get("score_away")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (h, a)):
            raise EvidenceBrainError("each event needs explicit score_home/score_away")
        is_home = row.get("team_is_home", str(row.get("venue", "")).lower() == "home")
        own, opp = (h, a) if is_home else (a, h)
        delta_own, delta_opp = own - prev[0], opp - prev[1]
        event_type_check = str(event.get("type", "")).lower()
        if delta_own < 0 or delta_opp < 0 or delta_own + delta_opp > 1:
            raise EvidenceBrainError("event score progression must be monotonic and increment by at most one goal")
        if event_type_check == "goal" and delta_own + delta_opp != 1:
            raise EvidenceBrainError("goal event must increment exactly one team's score")
        if event_type_check != "goal" and delta_own + delta_opp != 0:
            raise EvidenceBrainError("non-goal event cannot change the score")
        scorer = str(event.get("team_id"))
        if event_type_check == "goal":
            expected_scorer = str(row["team_id"]) if delta_own == 1 else str(row["opponent_id"])
            if scorer != expected_scorer:
                raise EvidenceBrainError("goal event team identity does not match score progression")
        duration = minute - last_minute
        own, opp = (h, a) if row.get("team_is_home", str(row.get("venue", "")).lower() == "home") else (a, h)
        if prev[0] > prev[1]:
            lead_minutes += duration
        elif prev[0] < prev[1]:
            trailing_minutes += duration
        else:
            level_minutes += duration
        event_type = str(event.get("type", "")).lower()
        event_team = str(event.get("team_id"))
        if event_type in {"subst", "substitution"}:
            if event_team == str(row["team_id"]):
                substitutions_for += 1
                if minute >= 75:
                    late_substitutions_for += 1
            elif event_team == str(row["opponent_id"]):
                substitutions_against += 1
                if minute >= 75:
                    late_substitutions_against += 1
        if event_type == "card" and ("red" in str(event.get("detail", "")).lower() or "second yellow" in str(event.get("detail", "")).lower()):
            if event_team == str(row["team_id"]):
                red_cards_for += 1
            elif event_team == str(row["opponent_id"]):
                red_cards_against += 1
        if event_type == "goal":
            scorer = event_team
            prior_own, prior_opp = prev
            if scorer == str(row["team_id"]):
                if prior_own < prior_opp:
                    goals_for_trailing += 1
                    if own == opp:
                        equalizer_events += 1
                elif prior_own == prior_opp:
                    goals_for_level += 1
            elif scorer == str(row["opponent_id"]) and prior_own > prior_opp:
                goals_against_leading += 1
            if (prior_own - prior_opp) * (own - opp) < 0:
                lead_changes += 1
        prev, last_minute = (own, opp), minute
    if prev != (row["goals_for"], row["goals_against"]):
        raise EvidenceBrainError("event timeline final score does not reconcile to verified match score")
    if prev[0] > prev[1]:
        lead_minutes += max(0.0, 90.0 - last_minute)
    elif prev[0] < prev[1]:
        trailing_minutes += max(0.0, 90.0 - last_minute)
    else:
        level_minutes += max(0.0, 90.0 - last_minute)
    return {
        "status": "VERIFIED_DERIVED_FROM_COMPLETE_RECONCILED_EVENT_TIMELINE",
        "metrics": {
            "minutes_leading": round(lead_minutes, 3),
            "minutes_level": round(level_minutes, 3),
            "minutes_trailing": round(trailing_minutes, 3),
            "goals_for_while_level": goals_for_level,
            "goals_for_while_trailing": goals_for_trailing,
            "goals_conceded_while_leading": goals_against_leading,
            "equalizer_goals": equalizer_events,
            "lead_changes": lead_changes,
            "substitutions_for": substitutions_for,
            "substitutions_against": substitutions_against,
            "late_substitutions_for_75_plus": late_substitutions_for,
            "late_substitutions_against_75_plus": late_substitutions_against,
            "red_cards_for": red_cards_for,
            "red_cards_against": red_cards_against,
        },
        "event_count": len(events),
        "timeline_hash": _digest(events),
        "limitation": "Score-state exposure is descriptive; intent and causal effects are not inferred.",
    }


def _row_features(row: Mapping[str, Any], cutoff: datetime,
                  opponent: Mapping[str, float] | None) -> dict[str, Any]:
    minutes_raw = row.get("minutes")
    minutes = float(minutes_raw) if isinstance(minutes_raw, (int, float)) and not isinstance(minutes_raw, bool) and minutes_raw > 0 else None
    days = max(0.0, (cutoff - _dt(row["match_utc"])).total_seconds() / 86400)
    weight = math.exp(-math.log(2) * days / 45.0)
    stats, opp_stats = row.get("team_stats") or {}, row.get("opponent_stats") or {}
    rates: dict[str, Any] = {}
    for metric in COUNT_METRICS:
        value = stats.get(metric)
        rates[f"{metric}_per90"] = None if value is None or minutes is None else round(float(value) * 90 / minutes, 5)
    for metric in FLOAT_METRICS:
        value = stats.get(metric)
        rates[f"{metric}_per90"] = None if value is None or minutes is None else round(float(value) * 90 / minutes, 5)
    for metric in RATE_METRICS:
        rates[metric] = _number(stats.get(metric), metric, high=100)
    shots = stats.get("shots")
    sot = stats.get("shots_on_target")
    rates["shot_accuracy_pct"] = (None if shots in (None, 0) or sot is None
                                  else round(100 * float(sot) / float(shots), 4))
    rates["shots_per_possession_pct"] = (
        None if stats.get("possession_pct") in (None, 0) or shots is None else
        round(float(shots) / (float(stats["possession_pct"]) / 100), 5))
    opponent_differential = {}
    for metric in COUNT_METRICS + FLOAT_METRICS:
        own_value, opponent_value = stats.get(metric), opp_stats.get(metric)
        if own_value is None or opponent_value is None or minutes is None:
            opponent_differential[f"{metric}_per90_difference"] = None
        else:
            opponent_differential[f"{metric}_per90_difference"] = round(
                (float(own_value) - float(opponent_value)) * 90 / minutes, 5)
    own_possession, opponent_possession = stats.get("possession_pct"), opp_stats.get("possession_pct")
    opponent_differential["possession_pct_difference"] = (
        round(float(own_possession) - float(opponent_possession), 4)
        if own_possession is not None and opponent_possession is not None else None
    )
    return {
        "match_id": str(row["match_id"]),
        "match_utc": _dt(row["match_utc"]).isoformat(),
        "opponent_id": str(row["opponent_id"]),
        "source_id": str(row["source_id"]),
        "evidence_record_id": str(row["evidence_record_id"]),
        "evidence_hash": _digest(row),
        "recency_days": round(days, 3),
        "recency_weight_half_life_45d": round(weight, 8),
        "result": "W" if row["goals_for"] > row["goals_against"] else
                  "D" if row["goals_for"] == row["goals_against"] else "L",
        "goals_for": row["goals_for"], "goals_against": row["goals_against"], "minutes": minutes,
        "goal_difference": row["goals_for"] - row["goals_against"],
        "team_stats_per90_or_rates": rates,
        "opponent_process_differential_per90": opponent_differential,
        "opponent_strength_pre_match": dict(opponent) if opponent else None,
        "opponent_strength_status": "VERIFIED_DERIVED" if opponent else "UNKNOWN_NO_LEAGUE_ROWS",
        "score_state": _state_metrics(row),
        "lineups": row.get("lineups"),
        "player_stats": row.get("player_stats"),
        "goal_events": row.get("goal_events"),
        "goal_sequence_complete": row.get("goal_sequence_complete"),
        "goal_events_source_id": row.get("goal_events_source_id"),
        "goal_events_sha256": row.get("goal_events_sha256"),
        "goal_sequence_recovery": row.get("goal_sequence_recovery"),
        "detail_status": row.get("detail_status"),
    }


def _player_rollup(rows: Sequence[Mapping[str, Any]], cutoff: datetime) -> dict[str, Any]:
    totals: dict[str, dict[str, Any]] = {}
    seen_rows = 0
    for row in rows:
        player_rows = row.get("player_stats")
        if player_rows is None:
            continue
        if not isinstance(player_rows, list):
            raise EvidenceBrainError("player_stats must be a list or null")
        for player in player_rows:
            if not isinstance(player, Mapping):
                raise EvidenceBrainError("player_stats entries must be objects")
            if str(player.get("team_id")) != str(row["team_id"]):
                continue
            pid = player.get("player_id")
            if pid is None or str(pid).strip() == "":
                continue
            key = str(pid)
            item = totals.setdefault(key, {
                "player_id": key, "player_name": player.get("player_name"),
                "appearances": 0, "match_records": 0, "minutes_total": 0.0, "minutes_samples": 0,
                "starts": 0, "substitute_appearances": 0,
                "goals": 0, "assists": 0, "shots": 0, "shots_on_target": 0,
                "rating_sum": 0.0, "rating_samples": 0, "positions": {},
                "minutes_last_7d": 0.0, "minutes_last_14d": 0.0,
                "appearances_last_7d": 0, "appearances_last_14d": 0,
                "match_ids": [], "evidence_record_ids": [],
            })
            item["match_records"] += 1
            item["match_ids"].append(str(row["match_id"]))
            item["evidence_record_ids"].append(str(row["evidence_record_id"]))
            days_ago = max(0.0, (cutoff - _dt(row["match_utc"])).total_seconds() / 86400)
            minutes = None
            if player.get("minutes") is not None:
                minutes = _number(player.get("minutes"), "player.minutes", high=130)
                item["minutes_total"] += minutes
                item["minutes_samples"] += 1
            positive_activity = False
            for metric in ("goals", "assists", "shots", "shots_on_target"):
                value = player.get(metric)
                if value is not None:
                    parsed = _number(value, f"player.{metric}")
                    item[metric] += parsed
                    positive_activity = positive_activity or parsed > 0
            played = (minutes is not None and minutes > 0) or positive_activity
            if played:
                item["appearances"] += 1
                if days_ago <= 7:
                    item["appearances_last_7d"] += 1
                if days_ago <= 14:
                    item["appearances_last_14d"] += 1
            if minutes is not None and days_ago <= 7:
                item["minutes_last_7d"] += minutes
            if minutes is not None and days_ago <= 14:
                item["minutes_last_14d"] += minutes
            if played and player.get("started") is True:
                item["starts"] += 1
            elif played and player.get("substitute") is True:
                item["substitute_appearances"] += 1
            rating = player.get("rating")
            if rating is not None:
                try:
                    parsed_rating = float(rating)
                except (TypeError, ValueError):
                    parsed_rating = None
                if parsed_rating is not None and math.isfinite(parsed_rating) and 0 <= parsed_rating <= 10:
                    item["rating_sum"] += parsed_rating
                    item["rating_samples"] += 1
            position = player.get("position")
            if position:
                item["positions"][str(position)] = item["positions"].get(str(position), 0) + 1
            seen_rows += 1
    if not totals:
        return {"status": "UNKNOWN_NO_PLAYER_MATCH_STATISTICS", "players": [],
                "player_records": 0, "limitations": "Player match statistics were not supplied."}
    players = []
    for item in totals.values():
        nmin, nrating = item.pop("minutes_samples"), item.pop("rating_samples")
        item["average_minutes_per_record"] = round(item["minutes_total"] / nmin, 3) if nmin else None
        item["average_rating"] = round(item["rating_sum"] / nrating, 3) if nrating else None
        item["shot_accuracy_pct"] = round(100 * item["shots_on_target"] / item["shots"], 3) if item["shots"] else None
        item["minutes_total"] = round(item["minutes_total"], 3)
        item["minutes_last_7d"] = round(item["minutes_last_7d"], 3)
        item["minutes_last_14d"] = round(item["minutes_last_14d"], 3)
        players.append(item)
    players.sort(key=lambda x: (x["minutes_total"], x["appearances"]), reverse=True)
    return {
        "status": "VERIFIED_DERIVED_FROM_PLAYER_MATCH_ROWS",
        "players": players, "unique_players": len(players), "player_records": seen_rows,
        "limitations": "Appearance samples are limited to supplied matches; no injury, fatigue, role suitability or causal impact is inferred.",
    }


def _lineup_rollup(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    formations, coaches, lineups = {}, {}, []
    for row in rows:
        sides = row.get("lineups")
        if sides is None:
            continue
        if not isinstance(sides, list):
            raise EvidenceBrainError("lineups must be a list or null")
        side = next((x for x in sides if str(x.get("team_id")) == str(row["team_id"])), None)
        if side is None:
            continue
        formation = side.get("formation")
        coach = side.get("coach") or {}
        coach_id = coach.get("id")
        if formation:
            formations[str(formation)] = formations.get(str(formation), 0) + 1
        if coach_id is not None:
            coaches[str(coach_id)] = coaches.get(str(coach_id), 0) + 1
        starters = []
        for entry in side.get("startXI") or []:
            player = entry.get("player") or {}
            if player.get("id") is not None:
                starters.append(str(player["id"]))
        lineups.append({
            "match_id": str(row["match_id"]), "formation": formation,
            "coach_id": str(coach_id) if coach_id is not None else None,
            "coach_name": coach.get("name"), "starter_ids": sorted(set(starters)),
            "evidence_record_id": str(row["evidence_record_id"]),
        })
    if not lineups:
        return {"status": "UNKNOWN_NO_VERIFIED_LINEUPS", "matches": []}
    overlaps = []
    for newer, older in zip(lineups, lineups[1:]):
        a, b = set(newer["starter_ids"]), set(older["starter_ids"])
        if a or b:
            overlaps.append(len(a & b) / len(a | b) if a | b else None)
    coach_ids = [x["coach_id"] for x in lineups if x["coach_id"] is not None]
    return {
        "status": "VERIFIED_DERIVED_FROM_LINEUP_RESPONSES",
        "formation_counts": formations, "coach_appearance_counts": coaches,
        "observed_coach_identity_changes": sum(a != b for a, b in zip(coach_ids, coach_ids[1:])),
        "adjacent_starting_xi_jaccard": round(sum(overlaps) / len(overlaps), 4) if overlaps else None,
        "matches": lineups,
        "limitations": "No coach tenure, tactical intent, injury status or causality is inferred; absent starter IDs remain unknown.",
    }


def _score_state_rollup(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    metric_names = (
        "minutes_leading", "minutes_level", "minutes_trailing",
        "goals_for_while_level", "goals_for_while_trailing",
        "goals_conceded_while_leading", "equalizer_goals", "lead_changes",
        "substitutions_for", "substitutions_against",
        "late_substitutions_for_75_plus", "late_substitutions_against_75_plus",
        "red_cards_for", "red_cards_against",
    )
    totals = {name: 0.0 for name in metric_names}
    verified, unknown = 0, 0
    for row in rows:
        state = _state_metrics(row)
        metrics = state.get("metrics")
        if not metrics:
            unknown += 1
            continue
        verified += 1
        for name in metric_names:
            totals[name] += float(metrics.get(name, 0))
    if not verified:
        return {"status": "UNKNOWN_NO_COMPLETE_SCORE_STATE_TIMELINES",
                "matches_with_complete_timeline": 0, "matches_unknown": unknown,
                "metrics": None}
    rates = {
        "goals_conceded_per90_while_leading": (
            round(totals["goals_conceded_while_leading"] * 90 / totals["minutes_leading"], 5)
            if totals["minutes_leading"] else None
        ),
        "goals_for_per90_while_level": (
            round(totals["goals_for_while_level"] * 90 / totals["minutes_level"], 5)
            if totals["minutes_level"] else None
        ),
        "goals_for_per90_while_trailing": (
            round(totals["goals_for_while_trailing"] * 90 / totals["minutes_trailing"], 5)
            if totals["minutes_trailing"] else None
        ),
        "equalizers_per90_while_trailing": (
            round(totals["equalizer_goals"] * 90 / totals["minutes_trailing"], 5)
            if totals["minutes_trailing"] else None
        ),
    }
    return {
        "status": "VERIFIED_DERIVED_FROM_COMPLETE_RECONCILED_EVENT_TIMELINES",
        "matches_with_complete_timeline": verified, "matches_unknown": unknown,
        "metrics": {k: round(v, 4) for k, v in totals.items()},
        "rates_per90_state_exposure": rates,
        "limitation": "Exposure-normalized descriptive rates only; no intent, causality or calibrated forecast effects.",
    }


def build_evidence_brain(*, fixture: Mapping[str, Any],
                         windows: Mapping[str, Sequence[Mapping[str, Any]]],
                         league_rows: Sequence[Mapping[str, Any]] = (),
                         minimum_matches: int = 5) -> dict[str, Any]:
    """Build four strictly separate windows; never silently fill absent features."""
    if not isinstance(fixture, Mapping):
        raise EvidenceBrainError("fixture must be an object")
    cutoff = _dt(fixture.get("evidence_cutoff_utc") or fixture.get("kickoff_utc"))
    if not fixture.get("fixture_id") or not fixture.get("home_team_id") or not fixture.get("away_team_id"):
        raise EvidenceBrainError("fixture identity and both team IDs are required")
    if fixture["home_team_id"] == fixture["away_team_id"]:
        raise EvidenceBrainError("home and away IDs must differ")
    if minimum_matches < 5:
        raise EvidenceBrainError("minimum_matches cannot be below five")
    strengths = _opponent_strength(league_rows, cutoff)
    output: dict[str, Any] = {}
    for key in WINDOWS:
        rows = windows.get(key)
        if rows is None:
            rows = []
        if not isinstance(rows, (list, tuple)):
            raise EvidenceBrainError(f"{key} must be a list")
        ordered = list(rows)
        ids = [str(r.get("match_id")) for r in ordered]
        if len(ids) != len(set(ids)):
            raise EvidenceBrainError(f"{key} contains duplicate match IDs")
        record_ids = [str(r.get("evidence_record_id", "")) for r in ordered]
        if len(record_ids) != len(set(record_ids)):
            raise EvidenceBrainError(f"{key} contains duplicate evidence record IDs")
        expected_team = str(fixture["home_team_id"] if key in ("run1_home_all_venue", "run2l_home_home") else fixture["away_team_id"])
        for row in ordered:
            _validate_match(row, cutoff)
            if str(row["team_id"]) != expected_team:
                raise EvidenceBrainError(f"{key} contains a match row for the wrong team identity")
        if ordered != sorted(ordered, key=lambda r: _dt(r["match_utc"]), reverse=True):
            raise EvidenceBrainError(f"{key} must be newest-first")
        expected_venue = "home" if key == "run2l_home_home" else "away" if key == "run2l_away_away" else None
        if expected_venue:
            wrong = [r for r in ordered if str(r.get("venue", "")).lower() != expected_venue]
            if wrong:
                raise EvidenceBrainError(f"{key} contains rows outside {expected_venue} venue")
        analyzed = []
        for row in ordered:
            analyzed.append(_row_features(row, cutoff, strengths.get(str(row["opponent_id"]))))
        count = len(analyzed)
        def weighted(metric: str) -> dict[str, Any]:
            vals = [(r[metric], r["recency_weight_half_life_45d"]) for r in analyzed
                    if r.get(metric) is not None]
            if not vals:
                return {"value": None, "status": "UNKNOWN_NO_VALID_VALUES", "n": 0}
            return {"value": round(sum(v*w for v,w in vals) / sum(w for _,w in vals), 6),
                    "status": "VERIFIED_DERIVED", "n": len(vals)}
        def weighted_nested(metric: str) -> dict[str, Any]:
            vals = [(r["team_stats_per90_or_rates"].get(metric), r["recency_weight_half_life_45d"])
                    for r in analyzed if r["team_stats_per90_or_rates"].get(metric) is not None]
            if not vals:
                return {"value": None, "status": "UNKNOWN_NO_VALID_VALUES", "n": 0}
            return {"value": round(sum(v*w for v,w in vals) / sum(w for _,w in vals), 6),
                    "status": "VERIFIED_DERIVED", "n": len(vals)}
        def weighted_differential(metric: str) -> dict[str, Any]:
            vals = [(r["opponent_process_differential_per90"].get(metric), r["recency_weight_half_life_45d"])
                    for r in analyzed if r["opponent_process_differential_per90"].get(metric) is not None]
            if not vals:
                return {"value": None, "status": "UNKNOWN_NO_VALID_VALUES", "n": 0}
            return {"value": round(sum(v*w for v,w in vals) / sum(w for _,w in vals), 6),
                    "status": "VERIFIED_DERIVED", "n": len(vals)}
        control_metrics = {
            "possession_pct": weighted_nested("possession_pct"),
            "possession_pct_difference": weighted_differential("possession_pct_difference"),
            "shots_per90_difference": weighted_differential("shots_per90_difference"),
            "xg_per90_difference": weighted_differential("xg_per90_difference"),
            "key_passes_per90_difference": weighted_differential("key_passes_per90_difference"),
        }
        score_state_summary = _score_state_rollup(ordered)
        capability_diagnostics = {
            "score_creation": {
                "status": "VERIFIED_DERIVED" if any(weighted_nested(m)["n"] for m in ("shots_per90", "xg_per90", "big_chances_per90")) else "UNKNOWN",
                "goals_for_per_match": weighted("goals_for"),
                "shots_per90": weighted_nested("shots_per90"),
                "xg_per90": weighted_nested("xg_per90"),
                "big_chances_per90": weighted_nested("big_chances_per90"),
            },
            "lead_protection": {
                "status": score_state_summary["status"],
                "minutes_leading": (score_state_summary.get("metrics") or {}).get("minutes_leading"),
                "goals_conceded_while_leading": (score_state_summary.get("metrics") or {}).get("goals_conceded_while_leading"),
                "goals_conceded_per90_while_leading": (score_state_summary.get("rates_per90_state_exposure") or {}).get("goals_conceded_per90_while_leading"),
            },
            "match_control": {
                "status": "VERIFIED_DERIVED" if any(v["n"] for v in control_metrics.values()) else "UNKNOWN",
                "team_process_observations": control_metrics,
                "limitation": "Overall process indicators only; possession/territory while leading remains UNKNOWN without state-linked tracking.",
            },
            "draw_breaking": {
                "status": score_state_summary["status"],
                "goals_for_while_level": (score_state_summary.get("metrics") or {}).get("goals_for_while_level"),
                "goals_for_per90_while_level": (score_state_summary.get("rates_per90_state_exposure") or {}).get("goals_for_per90_while_level"),
                "equalizer_goals_while_trailing": (score_state_summary.get("metrics") or {}).get("equalizer_goals"),
                "equalizers_per90_while_trailing": (score_state_summary.get("rates_per90_state_exposure") or {}).get("equalizers_per90_while_trailing"),
            },
            "composite_score": "NOT_COMPUTED_NO_CALIBRATED_WEIGHTS",
        }
        output[key] = {
            "status": "VERIFIED_DERIVED" if count >= minimum_matches else
                      "PARTIAL_LOW_SAMPLE" if count else "UNKNOWN_NO_VERIFIED_MATCHES",
            "sample_count": count, "minimum_target": minimum_matches,
            "sample_target_met": count >= minimum_matches,
            "matches": analyzed,
            "player_analysis": _player_rollup(ordered, cutoff),
            "lineup_coach_analysis": _lineup_rollup(ordered),
            "score_state_behavior": score_state_summary,
            "capability_diagnostics": capability_diagnostics,
            "weighted_summary": {
                "goals_for": weighted("goals_for"),
                "goals_against": weighted("goals_against"),
                "goal_difference": weighted("goal_difference"),
                "process_per90": {metric: weighted_nested(f"{metric}_per90") for metric in COUNT_METRICS + FLOAT_METRICS},
            },
            "missingness": {
                metric: sum(r["team_stats_per90_or_rates"].get(f"{metric}_per90" if metric in COUNT_METRICS + FLOAT_METRICS else metric) is None for r in analyzed)
                for metric in COUNT_METRICS + FLOAT_METRICS + RATE_METRICS
            },
            "source_ids": sorted({r["source_id"] for r in analyzed}),
            "evidence_record_ids": [r["evidence_record_id"] for r in analyzed],
            "window_hash": _digest([r["evidence_hash"] for r in analyzed]),
        }
    # Distinct windows may legitimately overlap in matches, but the two runs are never merged.
    return {
        "contract": "58321", "amendment": "AMD293",
        "module": "PROVENANCE_FIRST_FOOTBALL_EVIDENCE_BRAIN",
        "status": "EXECUTED_DIAGNOSTIC_ONLY",
        "fixture": dict(fixture),
        "cutoff_utc": cutoff.isoformat(),
        "opponent_strength_method": "Pre-cutoff league points-per-match and goal-difference-per-match; descriptive proxy, not a fitted rating.",
        "league_rows_used": sum(_dt(r["match_utc"]) < cutoff for r in league_rows),
        "windows": output,
        "run_independence": {
            "status": "SEPARATE_WINDOW_PAYLOADS_PRESERVED",
            "warning": "Acquisition independence must be asserted by upstream evidence manifests; this feature builder cannot prove separate retrieval.",
        },
        "analysis_boundaries": {
            "xg_and_chance_quality": "Only present when supplied in source fields; absent values remain null.",
            "player_role_minutes_fatigue_and_absence": "Requires separate player/lineup evidence; not inferred from team totals.",
            "coach_tenure_and_tactical_regime": "Requires dated verified coach/formation sources.",
            "possession_and_pressing": "Derived only when provider supplies corresponding metrics.",
            "score_state_behavior": "Derived only from complete, source-backed event timelines.",
            "causal_or_forecast_coefficients": "NOT_FITTED",
        },
        "consumer_contract": {
            "raw_evidence_to_features": "EXECUTED",
            "source_lineage_and_hashes": "EXECUTED",
            "four_engine_numeric_consumption": "NOT_EXECUTED",
            "forecast_effects": "BLOCKED_PENDING_CHRONOLOGICAL_CALIBRATION",
            "double_chance": "UNCHANGED_FAIL_CLOSED",
        },
        "release_eligible": False,
        "input_hash": _digest({"fixture": fixture, "windows": windows, "league_rows": league_rows}),
    }
