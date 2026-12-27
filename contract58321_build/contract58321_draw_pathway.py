"""AMD267: explicit draw-pathway and coach-response audit.

Descriptive evidence only. No unvalidated coefficient is allowed to alter 1/X/2.
Requires five complete, provenance-bearing event timelines per side.
"""
from __future__ import annotations
from hashlib import sha256
import json
import math
from typing import Any, Mapping, Sequence

class DrawPathwayError(ValueError):
    pass

def _digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()

def _state(event: Mapping[str, Any], team_is_home: bool) -> str:
    key = "score_state_before"
    value = event.get(key)
    if value in {"level", "leading", "trailing"}:
        return value
    sh, sa = event.get("score_home"), event.get("score_away")
    if isinstance(sh, bool) or isinstance(sa, bool) or not isinstance(sh, int) or not isinstance(sa, int):
        raise DrawPathwayError("every event requires explicit score_state_before or integer score snapshot")
    diff = sh - sa if team_is_home else sa - sh
    return "leading" if diff > 0 else "trailing" if diff < 0 else "level"

def _after_state(event: Mapping[str, Any], team_is_home: bool) -> str:
    value = event.get("score_state_after")
    if value in {"level", "leading", "trailing"}:
        return value
    sh, sa = event.get("score_home_after"), event.get("score_away_after")
    if isinstance(sh, bool) or isinstance(sa, bool) or not isinstance(sh, int) or not isinstance(sa, int):
        return ""
    diff = sh - sa if team_is_home else sa - sh
    return "leading" if diff > 0 else "trailing" if diff < 0 else "level"

def _analyze_side(rows: Sequence[Mapping[str, Any]], side: str, venue: str) -> dict:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or len(rows) < 5:
        raise DrawPathwayError(f"{side}: at least five recent {venue}-venue matches required")
    if len(rows) != 5:
        rows = list(rows)[:5]
    ids = []
    source_ids = []
    evidence_ids = []
    metrics = {
        "matches_ending_draw": 0, "matches_ending_win": 0,
        "lead_lost_to_draw": 0, "lead_lost_to_defeat": 0,
        "equalizers_scored_when_trailing": 0, "matches_ending_loss": 0,
        "draw_state_to_lead": 0, "draw_state_to_trailing": 0,
        "coach_changes_while_leading": 0, "coach_changes_while_level": 0,
        "coach_changes_while_trailing": 0, "matches_with_tactical_change": 0,
    }
    complete = True
    for row in rows:
        if not isinstance(row, Mapping):
            raise DrawPathwayError(f"{side}: malformed match row")
        mid = str(row.get("match_id", "")).strip()
        source = str(row.get("source_id", "")).strip()
        record = str(row.get("evidence_record_id", "")).strip()
        if not mid or not source or not record:
            raise DrawPathwayError(f"{side}: match_id, source_id and evidence_record_id are mandatory")
        if mid in ids:
            raise DrawPathwayError(f"{side}: duplicate match_id")
        if (row.get("venue") not in {"home", "away"} if venue == "all" else row.get("venue") != venue) or row.get("events_complete") is not True:
            raise DrawPathwayError(f"{side}:{mid}: wrong venue or events_complete is not true")
        team_id, opponent_id = row.get("team_id"), row.get("opponent_team_id")
        team_is_home = row.get("team_is_home")
        if not isinstance(team_is_home, bool):
            raise DrawPathwayError(f"{side}:{mid}: team_is_home boolean is required for team-relative score states")
        if team_id is None or opponent_id is None or team_id == opponent_id:
            raise DrawPathwayError(f"{side}:{mid}: team and opponent IDs required")
        events = row.get("events")
        if not isinstance(events, list) or not events:
            raise DrawPathwayError(f"{side}:{mid}: complete event list required")
        events = sorted(events, key=lambda e: (int(e.get("minute", -1)), str(e.get("event_id", ""))))
        match_metrics = {k: 0 for k in metrics}
        for ev in events:
            if not isinstance(ev, Mapping):
                raise DrawPathwayError(f"{side}:{mid}: malformed event")
            minute = ev.get("minute")
            if isinstance(minute, bool) or not isinstance(minute, (int, float)) or not 0 <= minute <= 130:
                raise DrawPathwayError(f"{side}:{mid}: invalid event minute")
            typ = str(ev.get("type", "")).lower()
            actor = "team" if ev.get("team_id") == team_id else "opponent" if ev.get("team_id") == opponent_id else "unknown"
            if typ == "goal":
                before = ev.get("score_state_before")
                after = ev.get("score_state_after")
                if before not in {"level", "leading", "trailing"} or after not in {"level", "leading", "trailing"}:
                    complete = False
                    continue
                if actor == "team" and before == "trailing" and after == "level":
                    match_metrics["equalizers_scored_when_trailing"] += 1
                if actor == "team" and before == "level" and after == "leading":
                    match_metrics["draw_state_to_lead"] += 1
                if actor == "opponent" and before == "level" and after == "trailing":
                    match_metrics["draw_state_to_trailing"] += 1
            if typ in {"substitution", "formation_change", "tactical_change"} and actor == "team":
                try:
                    state = _state(ev, team_is_home)
                except DrawPathwayError:
                    complete = False
                    continue
                key = {"leading":"coach_changes_while_leading","level":"coach_changes_while_level","trailing":"coach_changes_while_trailing"}[state]
                match_metrics[key] += 1
                match_metrics["matches_with_tactical_change"] = 1
        for key in metrics:
            metrics[key] += match_metrics[key]
        ids.append(mid); source_ids.append(source); evidence_ids.append(record)
        final_for, final_against = row.get("goals_for"), row.get("goals_against")
        if isinstance(final_for, int) and not isinstance(final_for, bool) and isinstance(final_against, int) and not isinstance(final_against, bool):
            if final_for == final_against:
                metrics["matches_ending_draw"] += 1
                if any(e.get("type") == "goal" and e.get("score_state_after") == "leading" and e.get("team_id") == team_id for e in events):
                    metrics["lead_lost_to_draw"] += 1
            elif final_for > final_against:
                metrics["matches_ending_win"] += 1
            else:
                metrics["matches_ending_loss"] += 1
                if any(e.get("type") == "goal" and e.get("score_state_after") == "leading" and e.get("team_id") == team_id for e in events):
                    metrics["lead_lost_to_defeat"] += 1
        else:
            complete = False
    if not complete:
        status = "PARTIAL_SCORE_STATE_OR_FINAL_SCORE_COVERAGE"
    else:
        status = "VERIFIED_DERIVED_DESCRIPTIVE"
    n = len(ids)
    rates = {k: round(v / n, 6) for k, v in metrics.items()}
    features = []
    for key, value in rates.items():
        features.append({
            "feature_id": f"amd267-{side}-{key}-{_digest(ids)[:12]}",
            "name": key, "value": value, "units": "events_or_matches_per_match",
            "numerator": metrics[key], "denominator": n, "sample_size": n,
            "match_ids": ids, "source_ids": source_ids, "evidence_record_ids": evidence_ids,
            "status": status,
            "uncertainty": "Five-match descriptive sample; no causal or population-level inference.",
        })
    return {"status": status, "venue": venue, "sample_size": n, "match_ids": ids,
            "source_ids": source_ids, "evidence_record_ids": evidence_ids,
            "counts": metrics, "rates_per_match": rates, "features": features}

def build_draw_pathway_audit(*, run1_home_recent: Sequence[Mapping[str, Any]],
                             run1_away_recent: Sequence[Mapping[str, Any]],
                             run2l_home_team_home: Sequence[Mapping[str, Any]],
                             run2l_away_team_away: Sequence[Mapping[str, Any]]) -> dict:
    """Analyze Run1 all-venue samples and independent Run2-L venue-specific samples separately."""
    r1h = _analyze_side(run1_home_recent, "home_team", "all")
    r1a = _analyze_side(run1_away_recent, "away_team", "all")
    r2h = _analyze_side(run2l_home_team_home, "home_team", "home")
    r2a = _analyze_side(run2l_away_team_away, "away_team", "away")
    statuses = [x["status"] for x in (r1h, r1a, r2h, r2a)]
    return {
        "module": "AMD267_DRAW_PATHWAY_AND_COACH_RESPONSE",
        "status": "VERIFIED_DERIVED_DESCRIPTIVE" if all(x == "VERIFIED_DERIVED_DESCRIPTIVE" for x in statuses) else "PARTIAL",
        "run1": {"home": r1h, "away": r1a},
        "run2l": {"home": r2h, "away": r2a},
        "draw_pathways": [
            "lead_lost_to_draw", "equalizers_scored_when_trailing",
            "matches_ending_draw", "draw_state_to_lead", "draw_state_to_trailing"
        ],
        "coach_response_states": ["coach_changes_while_leading", "coach_changes_while_level", "coach_changes_while_trailing"],
        "forecast_effect_status": "DESCRIPTIVE_ONLY_NO_CHRONOLOGICALLY_VALIDATED_COEFFICIENT",
        "probability_override": False,
        "policy": "These measured pathways must be retained in the forecast audit. They do not change 1/X/2 until a coefficient passes frozen chronological out-of-sample Brier and Log Loss validation and exact engine-input consumption is proven. Missing event states remain UNKNOWN, never zero."
    }
