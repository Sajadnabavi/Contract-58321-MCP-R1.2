"""AMD272: independent pre-match strength and draw diagnostics.

This module deliberately separates descriptive evidence from calibrated forecast
effects. It never picks a winner from unvalidated hand weights. Run1 and Run2-L
must call build_run_profile independently with disjoint evidence packages.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, isfinite
from statistics import mean, pstdev
from typing import Any, Mapping, Sequence

CLASSES = ("1", "X", "2")


class StrengthDrawError(ValueError):
    pass


def _dt(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise StrengthDrawError("date must be a non-empty ISO-8601 timestamp")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise StrengthDrawError("invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise StrengthDrawError("date must include timezone")
    return dt.astimezone(timezone.utc)


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise StrengthDrawError(f"{field} must be numeric, not boolean")
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise StrengthDrawError(f"{field} must be numeric") from exc
    if not isfinite(out):
        raise StrengthDrawError(f"{field} must be finite")
    return out


def _validate_sample(rows: Sequence[Mapping[str, Any]], *, run_id: str,
                     side: str, scope: str, kickoff_utc: str,
                     minimum: int = 5) -> list[dict[str, Any]]:
    if run_id not in ("RUN1", "RUN2L"):
        raise StrengthDrawError("run_id must be RUN1 or RUN2L")
    if side not in ("HOME", "AWAY"):
        raise StrengthDrawError("side must be HOME or AWAY")
    if scope not in ("ALL_VENUE", "HOME_ONLY", "AWAY_ONLY"):
        raise StrengthDrawError("invalid venue scope")
    if len(rows) < minimum:
        raise StrengthDrawError(f"{run_id}/{side}: sample {len(rows)}/{minimum}")
    cutoff = _dt(kickoff_utc)
    out, ids, dates = [], set(), []
    for row in rows:
        mid = str(row.get("match_id", "")).strip()
        if not mid or mid in ids:
            raise StrengthDrawError(f"{run_id}/{side}: distinct match_id required")
        ids.add(mid)
        when = _dt(row.get("date"))
        if when >= cutoff:
            raise StrengthDrawError(f"{run_id}/{side}: post-kickoff evidence")
        dates.append(when)
        venue = str(row.get("venue", "")).upper()
        if scope == "HOME_ONLY" and venue != "HOME":
            raise StrengthDrawError("Run2-L home sample contains non-home match")
        if scope == "AWAY_ONLY" and venue != "AWAY":
            raise StrengthDrawError("Run2-L away sample contains non-away match")
        if scope == "ALL_VENUE" and venue not in ("HOME", "AWAY"):
            raise StrengthDrawError("all-venue sample requires explicit venue")
        if not row.get("source_id"):
            raise StrengthDrawError(f"{run_id}/{side}/{mid}: source_id missing")
        gf = _finite(row.get("goals_for"), "goals_for")
        ga = _finite(row.get("goals_against"), "goals_against")
        raw_opp = row.get("opponent_strength")
        opp = None if raw_opp is None else _finite(raw_opp, "opponent_strength")
        if gf < 0 or ga < 0:
            raise StrengthDrawError("negative score")
        if opp is not None and not 0 <= opp <= 1:
            raise StrengthDrawError("opponent_strength must be a documented 0..1 pre-match rating")
        result = "W" if gf > ga else "D" if gf == ga else "L"
        out.append({**dict(row), "goals_for": gf, "goals_against": ga,
                    "opponent_strength": opp,
                    "opponent_strength_status": (
                        str(row.get("opponent_strength_status") or "UNKNOWN_NOT_SUPPLIED")
                        if opp is None else
                        str(row.get("opponent_strength_status") or "VERIFIED_DERIVED")
                    ),
                    "result": result})
    if dates != sorted(dates, reverse=True) or len(set(dates)) != len(dates):
        raise StrengthDrawError(f"{run_id}/{side}: rows must be newest-first with distinct dates")
    return out


def _profile(rows: Sequence[Mapping[str, Any]], run_id: str, side: str,
             scope: str) -> dict[str, Any]:
    n = len(rows)
    gf = [float(r["goals_for"]) for r in rows]
    ga = [float(r["goals_against"]) for r in rows]
    known_opponents = [
        (3 if r["result"] == "W" else 1 if r["result"] == "D" else 0,
         float(r["opponent_strength"]))
        for r in rows if r.get("opponent_strength") is not None
    ]
    opp = [rating for _, rating in known_opponents]
    points = [3 if r["result"] == "W" else 1 if r["result"] == "D" else 0 for r in rows]
    draws = sum(r["result"] == "D" for r in rows)
    return {
        "status": "VERIFIED_DERIVED",
        "run_id": run_id, "side": side, "scope": scope, "sample_size": n,
        "match_ids": [str(r["match_id"]) for r in rows],
        "source_ids": sorted({str(r["source_id"]) for r in rows}),
        "features": {
            "points_per_match": mean(points),
            "goal_difference_per_match": mean([a-b for a,b in zip(gf,ga)]),
            "goals_for_per_match": mean(gf),
            "goals_against_per_match": mean(ga),
            "draw_rate": draws/n,
            "opponent_strength_mean": mean(opp) if opp else None,
            "opponent_strength_coverage": len(opp) / n,
            "points_against_top_half_opponents": (
                mean([p for p,o in known_opponents if o >= 0.5])
                if any(o >= 0.5 for _,o in known_opponents) else None),
            "points_against_lower_half_opponents": (
                mean([p for p,o in known_opponents if o < 0.5])
                if any(o < 0.5 for _,o in known_opponents) else None),
            "goal_difference_sd": pstdev([a-b for a,b in zip(gf,ga)]),
        },
        "method": "Separate descriptive dimensions from completed pre-match results and supplied pre-match opponent ratings; no hand-weighted composite score.",
        "uncertainty": "Five-or-more match descriptive sample; opponent-strength coverage is reported separately; no calibrated predictive interval.",
        "limitations": ["opponent_strength must be independently sourced and time-valid",
                        "no lineup/player/coach effects unless supplied by a separate verified module",
                        "descriptive features are not forecast probabilities"],
    }


def reconcile_strength(home: Mapping[str, Any], away: Mapping[str, Any]) -> dict[str, Any]:
    """Compare evidence dimensions without manufacturing a winner from arbitrary weights."""
    hf, af = home["features"], away["features"]
    dimensions = ("points_per_match", "goal_difference_per_match",
                  "goals_for_per_match", "goals_against_per_match")
    comparisons = {}
    for key in dimensions:
        hv, av = hf.get(key), af.get(key)
        if hv is None or av is None:
            comparisons[key] = "UNKNOWN"
        elif key == "goals_against_per_match":
            comparisons[key] = "HOME_ADVANTAGE" if hv < av else "AWAY_ADVANTAGE" if av < hv else "TIED"
        else:
            comparisons[key] = "HOME_ADVANTAGE" if hv > av else "AWAY_ADVANTAGE" if av > hv else "TIED"
    home_votes = sum(v == "HOME_ADVANTAGE" for v in comparisons.values())
    away_votes = sum(v == "AWAY_ADVANTAGE" for v in comparisons.values())
    return {
        "dimensions": comparisons,
        "home_advantage_dimensions": home_votes,
        "away_advantage_dimensions": away_votes,
        "conflict": home_votes > 0 and away_votes > 0,
        "stronger_team_pick": None,
        "reason": "No calibrated coefficient registry; descriptive dimension count is not a strength probability or winner selection.",
    }


def draw_diagnostics(home_rows: Sequence[Mapping[str, Any]],
                     away_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Report observed draw/low-score evidence; event-level pathways remain UNKNOWN."""
    combined = list(home_rows) + list(away_rows)
    n = len(combined)
    draws = sum(r["result"] == "D" for r in combined)
    low_score_draws = sum((int(r["goals_for"]), int(r["goals_against"])) in
                          ((0, 0), (1, 1)) for r in combined)
    return {
        "status": "VERIFIED_DERIVED_RESULTS_ONLY",
        "sample_size": n,
        "observed_draw_rate": draws / n if n else None,
        "observed_0_0_or_1_1_rate": low_score_draws / n if n else None,
        "score_state_transitions": "UNKNOWN_NO_EVENT_TIMELINES",
        "equalizer_access": "UNKNOWN_NO_CHANCE_OR_EVENT_DATA",
        "equalizer_conversion": "UNKNOWN_NO_CHANCE_DENOMINATOR",
        "lead_protection": "UNKNOWN_NO_LEAD_STATE_TIMELINES",
        "draw_recovery": "UNKNOWN_NO_EVENT_TIMELINES",
        "late_equalizer_hazard": "UNKNOWN_NO_MINUTE_LEVEL_EVENTS",
        "full_k_k_scoreline_distribution": "NOT_ESTIMABLE_FROM_FINAL_RESULTS_ONLY",
        "warning": "Observed draw frequency is descriptive only; it is not a calibrated forecast probability.",
    }


def goal_timeline_metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Derive only goal-event state transitions; chance denominators remain UNKNOWN."""
    complete = []
    transitions = 0
    equalizers = 0
    late_equalizers = 0
    lead_opportunities = 0
    protected_leads = 0
    failed_leads = 0
    recoveries = 0
    audited_ids = []
    rejected_ids = []
    for row in rows:
        events = row.get("goal_events")
        if not isinstance(events, list) or len(events) != int(row["goals_for"]) + int(row["goals_against"]):
            rejected_ids.append(str(row.get("match_id")))
            continue
        venue = str(row.get("venue", "")).lower()
        if venue not in ("home", "away"):
            rejected_ids.append(str(row.get("match_id")))
            continue
        previous = (0, 0)
        sequence = []
        valid = True
        for event in events:
            try:
                h, a = int(event["scoreTeam1"]), int(event["scoreTeam2"])
                minute = int(event["matchMinute"])
            except (KeyError, TypeError, ValueError):
                valid = False
                break
            if min(h, a, minute) < 0 or h + a != previous[0] + previous[1] + 1:
                valid = False
                break
            state = (h-a) if venue == "home" else (a-h)
            old_state = (previous[0]-previous[1]) if venue == "home" else (previous[1]-previous[0])
            sequence.append((old_state, state, minute))
            previous = (h, a)
        if not valid or previous != ((int(row["goals_for"]), int(row["goals_against"])) if venue == "home"
                                     else (int(row["goals_against"]), int(row["goals_for"]))):
            rejected_ids.append(str(row.get("match_id")))
            continue
        complete.append(row)
        audited_ids.append(str(row.get("match_id")))
        had_lead = False
        for old_state, state, minute in sequence:
            if old_state != state:
                transitions += 1
            if state > 0:
                had_lead = True
            if old_state < 0 and state == 0:
                equalizers += 1
                recoveries += 1
                if minute >= 75:
                    late_equalizers += 1
        if had_lead:
            lead_opportunities += 1
            final_diff = int(row["goals_for"]) - int(row["goals_against"])
            if final_diff > 0:
                protected_leads += 1
            else:
                failed_leads += 1
    n = len(complete)
    return {
        "status": "VERIFIED_DERIVED_EVENT_PARTIAL" if n else "UNKNOWN_NO_COMPLETE_GOAL_TIMELINES",
        "complete_timelines": n,
        "rejected_or_missing_timelines": len(rejected_ids),
        "audited_match_ids": audited_ids,
        "rejected_match_ids": rejected_ids,
        "score_state_transitions_per_match": transitions / n if n else None,
        "observed_equalizer_events_per_match": equalizers / n if n else None,
        "late_equalizer_events_per_match_75_plus": late_equalizers / n if n else None,
        "lead_opportunities": lead_opportunities,
        "lead_protection_rate": protected_leads / lead_opportunities if lead_opportunities else None,
        "lead_loss_rate": failed_leads / lead_opportunities if lead_opportunities else None,
        "draw_recovery_events_per_match": recoveries / n if n else None,
        "equalizer_chance_access": "UNKNOWN_NO_CHANCE_DENOMINATOR",
        "equalizer_conversion": "UNKNOWN_NO_CHANCE_DENOMINATOR",
        "draw_persistence": "UNKNOWN_NO_TIME_IN_STATE_DATA",
        "late_equalizer_hazard": "UNKNOWN_NO_EXPOSURE_TIME_OR_SURVIVAL_DENOMINATOR",
        "method": "Validated goal score-after-event sequence; no inferred shots/chances or time-in-state.",
    }


def build_run_profile(*, run_id: str, kickoff_utc: str,
                      home_rows: Sequence[Mapping[str, Any]],
                      away_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Build a run in isolation; RUN2L requires independently reacquired venue samples."""
    if run_id == "RUN1":
        hscope = ascope = "ALL_VENUE"
    elif run_id == "RUN2L":
        hscope, ascope = "HOME_ONLY", "AWAY_ONLY"
    else:
        raise StrengthDrawError("run_id must be RUN1 or RUN2L")
    h = _validate_sample(home_rows, run_id=run_id, side="HOME", scope=hscope,
                         kickoff_utc=kickoff_utc)
    a = _validate_sample(away_rows, run_id=run_id, side="AWAY", scope=ascope,
                         kickoff_utc=kickoff_utc)
    hp = _profile(h, run_id, "HOME", hscope)
    ap = _profile(a, run_id, "AWAY", ascope)
    return {
        "run_id": run_id, "home": hp, "away": ap,
        "strength_reconciliation": reconcile_strength(hp, ap),
        "draw_diagnostics": draw_diagnostics(h, a),
        "forecast_status": "BLOCKED_NO_CHRONOLOGICALLY_VALIDATED_STRENGTH_DRAW_COEFFICIENTS",
        "consumer_status": "DIAGNOSTICS_ONLY_NOT_BOUND_TO_NATIVE_1X2",
    }


@dataclass(frozen=True)
class CalibrationRegistry:
    """Pre-registered multiclass softmax coefficients with chronological holdout proof."""
    model_id: str
    training_end_utc: str
    holdout_start_utc: str
    holdout_n: int
    baseline_brier: float
    model_brier: float
    baseline_logloss: float
    model_logloss: float
    coefficients: Mapping[str, Mapping[str, float]]

    def validate(self) -> None:
        if not self.model_id.strip():
            raise StrengthDrawError("model_id required")
        if _dt(self.holdout_start_utc) <= _dt(self.training_end_utc):
            raise StrengthDrawError("holdout must begin after training cutoff")
        if self.holdout_n < 1:
            raise StrengthDrawError("non-empty chronological holdout required")
        vals = (self.baseline_brier, self.model_brier,
                self.baseline_logloss, self.model_logloss)
        if not all(isfinite(float(x)) and float(x) >= 0 for x in vals):
            raise StrengthDrawError("validation metrics must be finite and nonnegative")
        if not (self.model_brier < self.baseline_brier and
                self.model_logloss < self.baseline_logloss):
            raise StrengthDrawError("model must beat baseline Brier and Log Loss")
        if set(self.coefficients) != set(CLASSES):
            raise StrengthDrawError("coefficients must define exactly 1, X, 2")
        if not self.coefficients["X"]:
            raise StrengthDrawError("draw class coefficients cannot be empty")
        for cls, mapping in self.coefficients.items():
            if not mapping:
                raise StrengthDrawError(f"{cls} coefficients cannot be empty")
            for key, value in mapping.items():
                _finite(value, f"coefficient {cls}.{key}")


def calibrated_probabilities(features: Mapping[str, float],
                             registry: CalibrationRegistry) -> dict[str, Any]:
    """Apply only a registry that passed chronological out-of-sample validation."""
    registry.validate()
    logits = {}
    for cls in CLASSES:
        logit = 0.0
        for key, coefficient in registry.coefficients[cls].items():
            if key not in features:
                raise StrengthDrawError(f"missing model feature: {key}")
            logit += _finite(features[key], key) * _finite(coefficient, f"{cls}.{key}")
        logits[cls] = logit
    peak = max(logits.values())
    exps = {k: exp(v - peak) for k, v in logits.items()}
    total = sum(exps.values())
    probs = {k: exps[k] / total for k in CLASSES}
    return {"model_id": registry.model_id, "probabilities": probs,
            "consumer_status": "CALIBRATED_REGISTRY_APPLIED"}
