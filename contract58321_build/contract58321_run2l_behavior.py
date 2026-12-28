"""Run2-L behavioral state features from explicit, provenance-bearing event timelines.

The builder never infers intent from possession or reputation. It only derives
rates/counts from complete event timelines carrying explicit score snapshots.
"""
from __future__ import annotations

from hashlib import sha256
from datetime import datetime, timezone
import json
import math
from typing import Any, Mapping, Sequence

ATTACK_EVENTS = {"shot", "shot_on_target", "big_chance", "box_entry"}
DEFENSIVE_EVENTS = {"clearance", "tackle", "interception", "block", "recovery"}
KNOWN_EVENTS = ATTACK_EVENTS | DEFENSIVE_EVENTS | {"goal", "substitution", "formation_change"}


class BehavioralEvidenceError(ValueError):
    pass


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(raw.encode("utf-8")).hexdigest()


def _score(event: Mapping[str, Any], prefix: str = "") -> tuple[int, int]:
    h = event.get(f"score_home{prefix}")
    a = event.get(f"score_away{prefix}")
    if isinstance(h, bool) or isinstance(a, bool) or not isinstance(h, int) or not isinstance(a, int):
        raise BehavioralEvidenceError("every event requires explicit integer score_home/score_away snapshots")
    if h < 0 or a < 0:
        raise BehavioralEvidenceError("score snapshots cannot be negative")
    return h, a


def _perspective_state(event: Mapping[str, Any], team_is_home: bool) -> str:
    h, a = _score(event)
    own, opp = (h, a) if team_is_home else (a, h)
    return "level" if own == opp else ("leading" if own > opp else "trailing")


def _event_team(event: Mapping[str, Any], team_id: Any, opponent_id: Any) -> str | None:
    value = event.get("team_id")
    if value == team_id:
        return "team"
    if opponent_id is not None and value == opponent_id:
        return "opponent"
    return None


def _complete_sample(rows: Sequence[Mapping[str, Any]], expected_venue: str, side: str) -> tuple[list[dict], list[str]]:
    if not isinstance(rows, (list, tuple)) or len(rows) < 5:
        raise BehavioralEvidenceError(f"{side}: five venue-specific match records are required")
    selected = list(rows[:5])
    ids, missing, match_times = [], [], []
    for row in selected:
        mid = str(row.get("match_id", "")).strip()
        if not mid or mid in ids:
            raise BehavioralEvidenceError(f"{side}: match IDs must be present and distinct")
        ids.append(mid)
        if str(row.get("venue", "")).lower() != expected_venue:
            raise BehavioralEvidenceError(f"{side}: expected {expected_venue}-venue sample")
        if not row.get("team_id") or not row.get("evidence_record_id") or not row.get("source_id"):
            raise BehavioralEvidenceError(f"{side}: team_id, source_id and evidence_record_id are required")
        stamp = row.get("match_utc")
        if not isinstance(stamp, str):
            raise BehavioralEvidenceError(f"{side}: timezone-aware match_utc is required")
        try:
            parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise BehavioralEvidenceError(f"{side}: invalid match_utc") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise BehavioralEvidenceError(f"{side}: match_utc must include timezone")
        match_times.append(parsed.astimezone(timezone.utc))
        if row.get("events_complete") is not True or not isinstance(row.get("events"), list) or not row.get("events"):
            missing.append(mid)
    if match_times != sorted(match_times, reverse=True) or len(set(match_times)) != len(match_times):
        raise BehavioralEvidenceError(f"{side}: five matches must be newest-first with distinct timestamps")
    return selected, missing


def _side_features(rows: Sequence[Mapping[str, Any]], side: str, venue: str) -> tuple[list[dict], dict]:
    team_is_home = venue == "home"
    evidence_ids = []
    source_ids = []
    match_ids = []
    events_by_match = []
    for row in rows:
        mid = str(row["match_id"])
        match_ids.append(mid)
        evidence_ids.append(str(row["evidence_record_id"]))
        source_ids.append(str(row["source_id"]))
        team_id, opponent_id = row["team_id"], row.get("opponent_team_id")
        events = sorted(row["events"], key=lambda e: (int(e.get("minute", -1)), str(e.get("event_id", ""))))
        if any(not isinstance(e, Mapping) for e in events):
            raise BehavioralEvidenceError(f"{side}:{mid}: malformed event")
        for event in events:
            minute = event.get("minute")
            if isinstance(minute, bool) or not isinstance(minute, (int, float)) or not 0 <= minute <= 130:
                raise BehavioralEvidenceError(f"{side}:{mid}: invalid event minute")
            if str(event.get("type", "")).lower() in KNOWN_EVENTS:
                _score(event)
        events_by_match.append((row, events, team_id, opponent_id))

    metrics = {
        "level_attacking_actions_per_match": [],
        "trailing_attacking_actions_per_match": [],
        "leading_attacking_actions_per_match": [],
        "opponent_shots_while_team_leading_per_match": [],
        "late_attacking_changes_per_match": [],
        "defensive_actions_while_level_per_match": [],
        "opponent_shots_while_team_level_per_match": [],
        "goals_from_shots_ratio": [],
        "xg_per_shot": [],
    }
    observed_state_matches = {"level": set(), "trailing": set(), "leading": set()}
    transition_counts = {"equalizers_after_trailing": 0, "attacks_after_equalizer": 0}
    total_shots = total_goals = 0
    xg_sum = 0.0
    xg_shots = 0
    goal_transition_complete = True
    equalizers_after_trailing = 0
    attacks_after_equalizer = 0
    for row, events, team_id, opponent_id in events_by_match:
        state_actions = {"level": 0, "trailing": 0, "leading": 0}
        opp_shots_leading = 0
        opp_shots_level = 0
        defensive_actions_level = 0
        late_attacking_changes = 0
        equalizer_positions = []
        for idx, event in enumerate(events):
            etype = str(event.get("type", "")).lower()
            actor = _event_team(event, team_id, opponent_id)
            state = _perspective_state(event, team_is_home)
            if state in observed_state_matches:
                observed_state_matches[state].add(str(row["match_id"]))
            if etype in ATTACK_EVENTS and actor == "team":
                state_actions[state] += 1
                if etype in {"shot", "shot_on_target"}:
                    total_shots += 1
                    if event.get("xg") is not None:
                        xg = float(event["xg"])
                        if not math.isfinite(xg) or not 0 <= xg <= 1:
                            raise BehavioralEvidenceError("xG must be finite and between 0 and 1")
                        xg_sum += xg
                        xg_shots += 1
            if etype in DEFENSIVE_EVENTS and actor == "team" and state == "level":
                defensive_actions_level += 1
            if etype == "goal" and actor == "team":
                total_goals += 1
                before = event.get("score_state_before")
                after = event.get("score_state_after")
                if before not in {"level", "trailing", "leading"} or after not in {"level", "trailing", "leading"}:
                    goal_transition_complete = False
                elif before == "trailing" and after == "level":
                    equalizers_after_trailing += 1
                    equalizer_positions.append(idx)
            if etype in {"shot", "shot_on_target"} and actor == "opponent" and state == "leading":
                opp_shots_leading += 1
            if etype in {"shot", "shot_on_target"} and actor == "opponent" and state == "level":
                opp_shots_level += 1
            if float(event["minute"]) >= 75 and actor == "team" and etype in {"substitution", "formation_change"}:
                direction = str(event.get("change_direction", "")).lower()
                if direction == "attacking":
                    late_attacking_changes += 1
        for pos in equalizer_positions:
            attacks_after_equalizer += sum(
                1 for event in events[pos + 1:]
                if _event_team(event, team_id, opponent_id) == "team"
                and str(event.get("type", "")).lower() in ATTACK_EVENTS
                and _perspective_state(event, team_is_home) == "level"
            )
        for state in ("level", "trailing", "leading"):
            metrics[f"{state}_attacking_actions_per_match"].append(state_actions[state])
        metrics["opponent_shots_while_team_leading_per_match"].append(opp_shots_leading)
        metrics["opponent_shots_while_team_level_per_match"].append(opp_shots_level)
        metrics["defensive_actions_while_level_per_match"].append(defensive_actions_level)
        metrics["late_attacking_changes_per_match"].append(late_attacking_changes)

    feature_specs = [
        ("level_attacking_actions_per_match", "actions/match", "Explicit team shots, big chances and box entries while score was level."),
        ("trailing_attacking_actions_per_match", "actions/match", "Explicit team shots, big chances and box entries while trailing."),
        ("leading_attacking_actions_per_match", "actions/match", "Explicit team shots, big chances and box entries while leading."),
        ("opponent_shots_while_team_leading_per_match", "shots/match", "Opponent shots recorded while this team was leading."),
        ("late_attacking_changes_per_match", "changes/match", "Explicit attacking substitutions or formation changes from minute 75."),
        ("defensive_actions_while_level_per_match", "actions/match", "Explicit team clearances, tackles, interceptions, blocks and recoveries while level; this is a defensive-activity proxy, not proof of intent."),
        ("opponent_shots_while_team_level_per_match", "shots/match", "Opponent shots recorded while the score was level; a pressure-against proxy, not proof of intent."),
    ]
    features = []
    for key, units, method in feature_specs:
        values = metrics[key]
        features.append({
            "feature_id": f"r2l-behavior-{side}-{key}-{_digest(match_ids)[:12]}",
            "name": key, "value": round(sum(values) / len(values), 8), "units": units,
            "status": "VERIFIED_DERIVED", "sample_size": len(rows),
            "match_ids": match_ids, "source_ids": source_ids, "evidence_record_ids": evidence_ids,
            "method": f"Arithmetic mean over five complete {venue}-venue event timelines. {method}",
            "uncertainty": "Descriptive five-match sample; no population-level confidence claim; sampling variability remains.",
        })
    if total_shots > 0:
        features.append({
            "feature_id": f"r2l-behavior-{side}-goals_from_shots-{_digest(match_ids)[:12]}",
            "name": "goals_from_shots_ratio", "value": round(total_goals / total_shots, 8),
            "units": "goals/shot", "status": "VERIFIED_DERIVED", "sample_size": len(rows),
            "match_ids": match_ids, "source_ids": source_ids, "evidence_record_ids": evidence_ids,
            "method": "Observed goals divided by observed team shots across five complete event timelines.",
            "uncertainty": "Small descriptive sample; shot attribution and event-feed completeness must be retained.",
        })
    if xg_shots > 0:
        features.append({
            "feature_id": f"r2l-behavior-{side}-xg_per_shot-{_digest(match_ids)[:12]}",
            "name": "xg_per_shot", "value": round(xg_sum / xg_shots, 8),
            "units": "xG/shot", "status": "VERIFIED_DERIVED", "sample_size": len(rows),
            "match_ids": match_ids, "source_ids": source_ids, "evidence_record_ids": evidence_ids,
            "method": "Mean explicit provider xG over shots with non-null xG; no imputation.",
            "uncertainty": "Only xG-labelled shots are included; coverage must be reported.",
        })
    if goal_transition_complete:
        features.extend([
            {
                "feature_id": f"r2l-behavior-{side}-equalizers-after-trailing-{_digest(match_ids)[:12]}",
                "name": "equalizers_after_trailing_per_match",
                "value": round(equalizers_after_trailing / len(rows), 8),
                "units": "equalizers/match", "status": "VERIFIED_DERIVED",
                "sample_size": len(rows), "match_ids": match_ids, "source_ids": source_ids, "evidence_record_ids": evidence_ids,
                "method": "Count of explicit team goals whose score_state_before=trailing and score_state_after=level, divided by five matches.",
                "uncertainty": "Descriptive five-match count; score-state transition tags must be source-complete.",
            },
            {
                "feature_id": f"r2l-behavior-{side}-attacks-after-equalizer-{_digest(match_ids)[:12]}",
                "name": "attacks_after_equalizer_per_match",
                "value": round(attacks_after_equalizer / len(rows), 8),
                "units": "attacking actions/match", "status": "VERIFIED_DERIVED",
                "sample_size": len(rows), "match_ids": match_ids, "source_ids": source_ids, "evidence_record_ids": evidence_ids,
                "method": "Team shots, big chances and box entries after an explicit trailing-to-level goal while the score remains level, divided by five matches.",
                "uncertainty": "Descriptive five-match count; no inference when goal transition tags are missing.",
            },
        ])
    return features, {
        "match_ids": match_ids, "source_ids": source_ids, "event_counts": [len(x[1]) for x in events_by_match],
        "observed_state_matches": {k: len(v) for k, v in observed_state_matches.items()},
        "transition_counts": {"equalizers_after_trailing": equalizers_after_trailing,
                              "attacks_after_equalizer": attacks_after_equalizer},
        "shots": total_shots, "goals": total_goals, "xg_coverage_shots": xg_shots,
        "goal_transition_state_complete": goal_transition_complete,
    }


def build_run2l_behavior_features(home_team_home: Sequence[Mapping[str, Any]],
                                 away_team_away: Sequence[Mapping[str, Any]]) -> dict:
    """Build independent venue-specific behavioral features for Run2-L only."""
    home_count = len(home_team_home) if isinstance(home_team_home, (list, tuple)) else 0
    away_count = len(away_team_away) if isinstance(away_team_away, (list, tuple)) else 0
    if home_count < 5 or away_count < 5:
        return {
            "status": "PARTIAL_LOW_SAMPLE",
            "features": [],
            "sample_quality": {
                "target_per_window": 5,
                "actual_counts": {"home_team_home": home_count, "away_team_away": away_count},
                "status": "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            },
            "missing_event_match_ids": {},
            "policy": "Behavioral coefficients are not inferred from fewer than five venue-specific match timelines; retain observed results separately and keep behavioral effects UNKNOWN.",
        }
    home, home_missing = _complete_sample(home_team_home, "home", "home_team")
    away, away_missing = _complete_sample(away_team_away, "away", "away_team")
    if home_missing or away_missing:
        return {
            "status": "PARTIAL_EVENT_COVERAGE",
            "features": [],
            "missing_event_match_ids": {"home_team_home": home_missing, "away_team_away": away_missing},
            "policy": "No numeric behavioral features are inferred from incomplete event timelines.",
        }
    hf, ha = _side_features(home, "home", "home")
    af, aa = _side_features(away, "away", "away")
    features = hf + af
    status = ("PARTIAL_SCORE_STATE_TRANSITIONS" if any(
        not x.get("goal_transition_state_complete", True) for x in (ha, aa)
    ) else ("VERIFIED_DERIVED" if features else "PARTIAL_NO_DERIVABLE_FEATURES"))
    return {
        "status": status,
        "features": features,
        "coverage": {"home_team_home": ha, "away_team_away": aa},
        "match_count": {"home_team_home": 5, "away_team_away": 5},
        "policy": "No possession-only intent inference; unknown states and absent xG remain unfilled.",
    }
