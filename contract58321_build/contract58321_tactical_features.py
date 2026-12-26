"""Contract 58321 mandatory tactical/competitive feature extraction.

Extracts descriptive, provenance-bearing numeric features from complete event timelines.
It never infers coach intent, fills missing events with zero, or invents goal-rate coefficients.
Only a separately validated coefficient registry may turn these features into forecast effects.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from statistics import mean, stdev
from typing import Any, Mapping, Sequence

ATTACK_TYPES = {"shot", "shot_on_target", "big_chance", "box_entry"}
DEFENCE_TYPES = {"tackle", "interception", "block", "clearance", "recovery"}
MECHANISMS = {"set_piece", "counterattack", "cross", "positional", "direct", "unknown"}
STATES = {"level", "leading", "trailing"}
TACTICAL_CHANGE_TYPES = {"substitution", "formation_change", "tactical_change"}


class TacticalEvidenceError(ValueError):
    """Malformed or insufficient source-backed tactical evidence."""


def _digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _utc(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TacticalEvidenceError("match_utc must be timezone-aware ISO-8601")
    from datetime import datetime, timezone
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TacticalEvidenceError("invalid match_utc") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise TacticalEvidenceError("match_utc must include timezone")
    return dt.astimezone(timezone.utc).isoformat()


def _validate_rows(rows: Sequence[Mapping[str, Any]], venue: str, side: str) -> tuple[list[Mapping[str, Any]], list[str]]:
    if not isinstance(rows, (list, tuple)) or len(rows) < 5:
        return [], ["FIVE_MATCH_SAMPLE_MISSING"]
    chosen = list(rows[:5])
    ids, missing = [], []
    times = []
    for row in chosen:
        if not isinstance(row, Mapping):
            raise TacticalEvidenceError(f"{side}: malformed match record")
        mid = str(row.get("match_id", "")).strip()
        if not mid or mid in ids:
            raise TacticalEvidenceError(f"{side}: five distinct match IDs required")
        ids.append(mid)
        if venue and str(row.get("venue", "")).lower() != venue:
            raise TacticalEvidenceError(f"{side}: expected {venue} venue sample")
        times.append(_utc(row.get("match_utc")))
        if not row.get("source_id") or not row.get("evidence_record_id"):
            raise TacticalEvidenceError(f"{side}:{mid}: source and evidence record IDs required")
        if row.get("events_complete") is not True or not isinstance(row.get("events"), list) or not row.get("events"):
            missing.append(mid)
    if times != sorted(times, reverse=True) or len(set(times)) != 5:
        raise TacticalEvidenceError(f"{side}: five matches must be newest-first with distinct timestamps")
    return chosen, missing


def _state(event: Mapping[str, Any], is_home: bool) -> str:
    h, a = event.get("score_home"), event.get("score_away")
    if isinstance(h, bool) or isinstance(a, bool) or not isinstance(h, int) or not isinstance(a, int) or min(h, a) < 0:
        raise TacticalEvidenceError("every recognized tactical event needs explicit integer score_home/score_away")
    own, opp = (h, a) if is_home else (a, h)
    return "level" if own == opp else ("leading" if own > opp else "trailing")


def _event_team(event: Mapping[str, Any], team_id: Any, opponent_id: Any) -> str | None:
    if event.get("team_id") == team_id:
        return "team"
    if opponent_id is not None and event.get("team_id") == opponent_id:
        return "opponent"
    return None


def _summarize(rows: Sequence[Mapping[str, Any]], side: str, is_home: bool) -> tuple[list[dict], dict]:
    per_match: dict[str, list[float]] = {
        "attacks_per_match": [], "shots_per_match": [], "box_entries_per_match": [],
        "big_chances_per_match": [], "set_piece_attacks_per_match": [],
        "counterattack_attacks_per_match": [], "cross_attacks_per_match": [],
        "opponent_shots_while_leading_per_match": [],
        "opponent_shots_while_level_per_match": [],
        "opponent_shots_while_trailing_per_match": [],
        "attacks_while_level_per_match": [], "attacks_while_trailing_per_match": [],
        "attacks_while_leading_per_match": [], "defensive_actions_per_match": [],
        "goals_after_trailing_per_match": [], "goals_conceded_after_leading_per_match": [],
        "lead_lost_per_match": [],
        "opponent_attacks_per_match": [], "opponent_box_entries_per_match": [],
        "opponent_big_chances_per_match": [], "opponent_set_piece_attacks_per_match": [],
        "opponent_counterattack_attacks_per_match": [], "opponent_cross_attacks_per_match": [],
        "opponent_goals_per_match": [], "opponent_set_piece_goals_per_match": [],
        "own_goals_per_match": [], "own_set_piece_goals_per_match": [],
        "substitutions_per_match": [], "formation_changes_per_match": [],
        "tactical_changes_per_match": [], "substitutions_while_trailing_per_match": [],
        "substitutions_while_leading_per_match": [], "tactical_changes_while_trailing_per_match": [],
        "tactical_changes_while_leading_per_match": [],
    }
    source_ids, evidence_ids, match_ids = [], [], []
    xg_values = []
    transition_coverage = 0
    event_coverage = []
    for row in rows:
        mid = str(row["match_id"])
        match_ids.append(mid)
        source_ids.append(str(row["source_id"]))
        evidence_ids.append(str(row["evidence_record_id"]))
        team_id, opponent_id = row.get("team_id"), row.get("opponent_team_id")
        if team_id is None:
            raise TacticalEvidenceError(f"{side}:{mid}: team_id missing")
        events = row["events"]
        if any(not isinstance(e, Mapping) for e in events):
            raise TacticalEvidenceError(f"{side}:{mid}: malformed event")
        events = sorted(events, key=lambda e: (float(e.get("minute", -1)), str(e.get("event_id", ""))))
        counts = {k: 0.0 for k in per_match}
        previous_state = "level"
        had_lead = False
        lead_lost = False
        trailing_goals = 0
        conceded_after_lead = 0
        for event in events:
            etype = str(event.get("type", "")).lower()
            if etype not in ATTACK_TYPES | DEFENCE_TYPES | {"goal"} | TACTICAL_CHANGE_TYPES:
                continue
            minute = event.get("minute")
            if isinstance(minute, bool) or not isinstance(minute, (int, float)) or not 0 <= minute <= 130:
                raise TacticalEvidenceError(f"{side}:{mid}: invalid event minute")
            actor = _event_team(event, team_id, opponent_id)
            if etype in TACTICAL_CHANGE_TYPES:
                if actor == "team":
                    if etype == "substitution":
                        counts["substitutions_per_match"] += 1
                    elif etype == "formation_change":
                        counts["formation_changes_per_match"] += 1
                    elif etype == "tactical_change":
                        counts["tactical_changes_per_match"] += 1
                    if isinstance(event.get("score_home"), int) and isinstance(event.get("score_away"), int):
                        change_state = _state(event, is_home)
                        if etype == "substitution" and change_state == "trailing":
                            counts["substitutions_while_trailing_per_match"] += 1
                        elif etype == "substitution" and change_state == "leading":
                            counts["substitutions_while_leading_per_match"] += 1
                        if etype in {"formation_change", "tactical_change"} and change_state == "trailing":
                            counts["tactical_changes_while_trailing_per_match"] += 1
                        elif etype in {"formation_change", "tactical_change"} and change_state == "leading":
                            counts["tactical_changes_while_leading_per_match"] += 1
                continue
            row_is_home = bool(row.get("team_is_home", is_home))
            state = _state(event, row_is_home)
            if actor == "team" and state == "leading":
                had_lead = True
            if actor == "team" and etype in ATTACK_TYPES:
                counts["attacks_per_match"] += 1
                if etype in {"shot", "shot_on_target"}:
                    counts["shots_per_match"] += 1
                    if event.get("xg") is not None:
                        xg = float(event["xg"])
                        if not math.isfinite(xg) or not 0 <= xg <= 1:
                            raise TacticalEvidenceError("xG must be finite and in [0,1]")
                        xg_values.append(xg)
                if etype == "box_entry":
                    counts["box_entries_per_match"] += 1
                if etype == "big_chance":
                    counts["big_chances_per_match"] += 1
                mechanism = str(event.get("mechanism", "unknown")).lower()
                if mechanism not in MECHANISMS:
                    raise TacticalEvidenceError(f"unknown attack mechanism: {mechanism}")
                if mechanism == "set_piece":
                    counts["set_piece_attacks_per_match"] += 1
                elif mechanism == "counterattack":
                    counts["counterattack_attacks_per_match"] += 1
                elif mechanism == "cross":
                    counts["cross_attacks_per_match"] += 1
                if state == "level":
                    counts["attacks_while_level_per_match"] += 1
                elif state == "trailing":
                    counts["attacks_while_trailing_per_match"] += 1
                else:
                    counts["attacks_while_leading_per_match"] += 1
            if actor == "opponent" and etype in ATTACK_TYPES:
                counts["opponent_attacks_per_match"] += 1
                if etype == "box_entry":
                    counts["opponent_box_entries_per_match"] += 1
                elif etype == "big_chance":
                    counts["opponent_big_chances_per_match"] += 1
                mechanism = str(event.get("mechanism", "unknown")).lower()
                if mechanism not in MECHANISMS:
                    raise TacticalEvidenceError(f"unknown opponent attack mechanism: {mechanism}")
                if mechanism == "set_piece":
                    counts["opponent_set_piece_attacks_per_match"] += 1
                elif mechanism == "counterattack":
                    counts["opponent_counterattack_attacks_per_match"] += 1
                elif mechanism == "cross":
                    counts["opponent_cross_attacks_per_match"] += 1
            if actor == "opponent" and etype in {"shot", "shot_on_target"}:
                key = {"leading": "opponent_shots_while_leading_per_match",
                       "level": "opponent_shots_while_level_per_match",
                       "trailing": "opponent_shots_while_trailing_per_match"}[state]
                counts[key] += 1
            if actor == "team" and etype in DEFENCE_TYPES:
                counts["defensive_actions_per_match"] += 1
            if etype == "goal":
                before = event.get("score_state_before")
                after = event.get("score_state_after")
                mechanism = str(event.get("mechanism", "unknown")).lower()
                if mechanism not in MECHANISMS:
                    raise TacticalEvidenceError(f"unknown goal mechanism: {mechanism}")
                if actor == "team":
                    counts["own_goals_per_match"] += 1
                    if mechanism == "set_piece":
                        counts["own_set_piece_goals_per_match"] += 1
                elif actor == "opponent":
                    counts["opponent_goals_per_match"] += 1
                    if mechanism == "set_piece":
                        counts["opponent_set_piece_goals_per_match"] += 1
                if before in STATES and after in STATES:
                    transition_coverage += 1
                    if actor == "team" and before == "trailing" and after == "level":
                        trailing_goals += 1
                    # A lost lead includes conceding the equalizer OR going directly
                    # from a lead to trailing; do not miss the latter transition.
                    if actor == "opponent" and before == "leading" and after in {"level", "trailing"}:
                        conceded_after_lead += 1
                        lead_lost = True
        counts["goals_after_trailing_per_match"] = float(trailing_goals)
        counts["goals_conceded_after_leading_per_match"] = float(conceded_after_lead)
        counts["lead_lost_per_match"] = float(lead_lost)
        for key in per_match:
            per_match[key].append(counts[key])
        event_coverage.append(len(events))
    features = []
    for name, values in per_match.items():
        features.append({
            "feature_id": f"tactical-{side}-{name}-{_digest(match_ids)[:12]}",
            "name": name, "side": side, "value": round(mean(values), 8), "units": "events/match",
            "sample_size": len(values), "sample_sd": round(stdev(values), 8) if len(values) > 1 else None,
            "match_ids": match_ids, "source_ids": sorted(set(source_ids)),
            "evidence_record_ids": sorted(set(evidence_ids)),
            "method": "Arithmetic mean of explicit event counts across the five most recent eligible match timelines; no missing-event imputation.",
            "uncertainty": "Five-match descriptive sample; sample SD is not a calibrated forecast interval.",
            "status": "VERIFIED_DERIVED",
        })
    if xg_values:
        features.append({
            "feature_id": f"tactical-{side}-xg_per_shot-{_digest(match_ids)[:12]}",
            "name": "xg_per_shot", "side": side, "value": round(mean(xg_values), 8), "units": "xG/shot",
            "sample_size": len(xg_values), "sample_sd": round(stdev(xg_values), 8) if len(xg_values) > 1 else None,
            "match_ids": match_ids, "source_ids": sorted(set(source_ids)),
            "evidence_record_ids": sorted(set(evidence_ids)),
            "method": "Mean provider-labelled xG for shots with explicit xG; unlabelled shots excluded, not imputed.",
            "uncertainty": "Shot-level sample variability; xG provider/model identity must be retained.",
            "status": "VERIFIED_DERIVED",
        })
    return features, {
        "match_ids": match_ids, "source_ids": sorted(set(source_ids)),
        "event_counts": event_coverage, "goal_transition_events": transition_coverage,
        "xg_shots": len(xg_values), "sample_matches": len(rows),
    }


def _head_to_head_features(samples: Mapping[str, Any], home_team_id: Any, away_team_id: Any) -> tuple[str, list[dict], dict]:
    """Analyze direct H2H mechanisms when genuine event-level records are available."""
    rows = samples.get("head_to_head")
    if rows is None:
        return "NOT_PROVIDED", [], {"match_ids": [], "missing_match_ids": []}
    if not isinstance(rows, list) or not rows:
        return "PARTIAL_H2H_COVERAGE", [], {"match_ids": [], "missing_match_ids": []}
    ids, times, missing = [], [], []
    for row in rows:
        if not isinstance(row, Mapping):
            raise TacticalEvidenceError("head_to_head: malformed match record")
        mid = str(row.get("match_id", "")).strip()
        if not mid or mid in ids:
            raise TacticalEvidenceError("head_to_head: distinct match IDs required")
        ids.append(mid)
        times.append(_utc(row.get("match_utc")))
        if {row.get("home_team_id"), row.get("away_team_id")} != {home_team_id, away_team_id}:
            raise TacticalEvidenceError(f"head_to_head:{mid}: teams do not match the current fixture")
        if not row.get("source_id") or not row.get("evidence_record_id"):
            raise TacticalEvidenceError(f"head_to_head:{mid}: source and evidence record IDs required")
        if row.get("events_complete") is not True or not isinstance(row.get("events"), list) or not row.get("events"):
            missing.append(mid)
    if times != sorted(times, reverse=True) or len(set(times)) != len(times):
        raise TacticalEvidenceError("head_to_head: matches must be newest-first with distinct timestamps")
    if missing:
        return "PARTIAL_H2H_EVENT_COVERAGE", [], {"match_ids": ids, "missing_match_ids": missing}
    home_rows, away_rows = [], []
    for row in rows:
        home_rows.append({**row, "team_id": home_team_id, "opponent_team_id": away_team_id,
                          "team_is_home": row["home_team_id"] == home_team_id})
        away_rows.append({**row, "team_id": away_team_id, "opponent_team_id": home_team_id,
                          "team_is_home": row["home_team_id"] == away_team_id})
    home_features, home_coverage = _summarize(home_rows, "h2h_home", True)
    away_features, away_coverage = _summarize(away_rows, "h2h_away", True)
    return "VERIFIED_DERIVED", home_features + away_features, {
        "match_ids": ids, "missing_match_ids": [], "home": home_coverage, "away": away_coverage,
    }


def build_tactical_features(run_label: str, samples: Mapping[str, Any]) -> dict:
    """Mandatory both-team tactical analysis: Run1 all venue; Run2-L venue-specific."""
    if run_label == "RUN1":
        specs = (("home_recent", "", "home", True),
                 ("away_recent", "", "away", False))
    elif run_label == "RUN2L":
        specs = (("home_team_home", "home", "home", True),
                 ("away_team_away", "away", "away", False))
    else:
        raise ValueError("run_label must be RUN1 or RUN2L")
    sides, missing = {}, {}
    all_features = []
    for key, venue, side, is_home in specs:
        rows, missing_ids = _validate_rows(samples.get(key, []), venue, side)
        if not rows:
            missing[key] = missing_ids
            continue
        if missing_ids:
            missing[key] = missing_ids
            sides[key] = {"status": "PARTIAL_EVENT_COVERAGE", "missing_match_ids": missing_ids}
            continue
        features, coverage = _summarize(rows, side, is_home)
        sides[key] = {"status": "VERIFIED_DERIVED", "coverage": coverage}
        all_features.extend(features)
    status = "VERIFIED_DERIVED" if len(sides) == 2 and all(x.get("status") == "VERIFIED_DERIVED" for x in sides.values()) else "PARTIAL_EVENT_COVERAGE"
    # Explicit attack-vulnerability interactions: the attacking team's observed
    # mechanism rate is paired with the opponent's observed concession rate.
    # These are numeric matchup features, not probability effects; a validated
    # chronological coefficient is still required before changing a forecast.
    if status == "VERIFIED_DERIVED":
        by_name = {f"{f.get('side')}_{f['name']}": f for f in all_features if f.get("side")}
        interactions = (
            ("home_set_piece_vs_away_vulnerability", "home", "set_piece_attacks_per_match", "away", "opponent_set_piece_attacks_per_match"),
            ("away_set_piece_vs_home_vulnerability", "away", "set_piece_attacks_per_match", "home", "opponent_set_piece_attacks_per_match"),
            ("home_cross_vs_away_vulnerability", "home", "cross_attacks_per_match", "away", "opponent_cross_attacks_per_match"),
            ("away_cross_vs_home_vulnerability", "away", "cross_attacks_per_match", "home", "opponent_cross_attacks_per_match"),
            ("home_counter_vs_away_vulnerability", "home", "counterattack_attacks_per_match", "away", "opponent_counterattack_attacks_per_match"),
            ("away_counter_vs_home_vulnerability", "away", "counterattack_attacks_per_match", "home", "opponent_counterattack_attacks_per_match"),
        )
        for name, attack_side, attack_key, defense_side, defense_key in interactions:
            attack = by_name.get(f"{attack_side}_{attack_key}")
            defense = by_name.get(f"{defense_side}_{defense_key}")
            if attack and defense:
                ids = sorted(set(attack["match_ids"] + defense["match_ids"]))
                all_features.append({
                    "feature_id": f"tactical-matchup-{name}-{_digest(ids)[:12]}",
                    "name": name, "value": round(float(attack["value"]) * float(defense["value"]), 8),
                    "units": "(attacks/match)*(concessions/match)",
                    "sample_size": min(int(attack["sample_size"]), int(defense["sample_size"])),
                    "sample_sd": None, "match_ids": ids,
                    "source_ids": sorted(set(attack["source_ids"] + defense["source_ids"])),
                    "evidence_record_ids": sorted(set(attack["evidence_record_ids"] + defense["evidence_record_ids"])),
                    "method": "Product of independently derived five-match attacking mechanism frequency and opposing defensive concession frequency.",
                    "uncertainty": "Interaction of two five-match descriptive samples; not a calibrated goal or 1X2 effect.",
                    "status": "VERIFIED_DERIVED",
                })
    # H2H is an additional evidence stream, never a substitute for either team's
    # mandatory five-match sample. Its absence is explicit UNKNOWN, not zero.
    home_team_id = (samples.get(specs[0][0]) or [{}])[0].get("team_id") if samples.get(specs[0][0]) else None
    away_team_id = (samples.get(specs[1][0]) or [{}])[0].get("team_id") if samples.get(specs[1][0]) else None
    h2h_status, h2h_features, h2h_coverage = _head_to_head_features(samples, home_team_id, away_team_id) if home_team_id is not None and away_team_id is not None else ("NOT_EVALUABLE_FIXTURE_TEAM_IDS_MISSING", [], {"match_ids": [], "missing_match_ids": []})
    if h2h_status == "VERIFIED_DERIVED":
        all_features.extend(h2h_features)
    # Do not let a one-sided tactical sample influence a two-team matchup forecast.
    if status != "VERIFIED_DERIVED":
        all_features = []
    return {
        "status": status, "run": run_label, "features": all_features,
        "head_to_head_status": h2h_status, "head_to_head_coverage": h2h_coverage,
        "sides": sides, "missing": missing,
        "feature_policy": "Descriptive features are always retained; they alter forecast parameters only through a registered chronological coefficient mapping. No coefficient is invented.",
        "numeric_feature_count": len(all_features),
        "forecast_effect_status": "NO_VALIDATED_COEFFICIENTS_APPLIED",
        "coach_intent": "NOT_INFERRED; only observed tactical changes and actions are described",
    }
