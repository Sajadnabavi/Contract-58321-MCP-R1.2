"""AMD292 additive decision guards and evidence-based strength diagnostics.

Diagnostics only: this module does not invent fitted coefficients or claim calibration.
Callers must supply provenance-validated pre-match observations.
"""
from __future__ import annotations
from datetime import datetime
from hashlib import sha256
import json
import math
from typing import Any, Iterable, Mapping

CLASSES = ("1", "X", "2")
VENUES = ("home", "away")


class AMD292ValidationError(ValueError):
    """An evidence or probability contract was violated."""


def _number(value: Any, label: str, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AMD292ValidationError(f"{label} must be numeric")
    value = float(value)
    if not math.isfinite(value) or value < minimum:
        raise AMD292ValidationError(f"{label} is outside its valid numeric domain")
    return value


def validate_1x2(vector: Mapping[str, Any], tolerance: float = 1e-8) -> dict[str, float]:
    """Validate a full unconditional 1/X/2 vector; never normalize invalid input."""
    if set(vector) != set(CLASSES):
        raise AMD292ValidationError("probability vector must contain exactly 1, X and 2")
    out = {key: _number(vector[key], f"p{key}") for key in CLASSES}
    if any(value > 1 for value in out.values()) or abs(sum(out.values()) - 1) > tolerance:
        raise AMD292ValidationError("probabilities must be in [0,1] and sum to one")
    return out


def coverage_probabilities(vector: Mapping[str, Any]) -> dict[str, float]:
    """Calculate all double-chance probabilities from the same unconditional vector."""
    p = validate_1x2(vector)
    return {"1X": p["1"] + p["X"], "X2": p["X"] + p["2"], "12": p["1"] + p["2"]}


def top_class(vector: Mapping[str, Any]) -> str:
    p = validate_1x2(vector)
    return max(CLASSES, key=lambda key: (p[key], key == "X", key == "1"))


def audit_two_runs(run1: Mapping[str, Any], run2l: Mapping[str, Any]) -> dict[str, Any]:
    """Expose independent-run disagreement; never average runs or hide direction."""
    p1, p2 = validate_1x2(run1), validate_1x2(run2l)
    first, second = top_class(p1), top_class(p2)
    return {
        "run1_vector": p1, "run2l_vector": p2,
        "run1_top_class": first, "run2l_top_class": second,
        "top_class_agreement": first == second,
        "disagreement": None if first == second else {
            "run1_margin": p1[first] - max(v for k, v in p1.items() if k != first),
            "run2l_margin": p2[second] - max(v for k, v in p2.items() if k != second),
            "release_action": "REQUIRE_EVIDENCE_RECONCILIATION",
        },
        "probabilities_averaged": False,
    }


def _weighted_mean(values: list[float], weights: list[float]) -> float:
    denominator = sum(weights)
    if not values or denominator <= 0:
        raise AMD292ValidationError("weighted mean requires observations")
    return sum(v * w for v, w in zip(values, weights)) / denominator


def opponent_adjusted_team_strength(
    matches: Iterable[Mapping[str, Any]], *, venue: str,
    league_attack_baseline: float, league_defence_baseline: float,
    recency_decay: float = 0.85, prior_matches: float = 5.0,
    minimum_matches: int = 5,
) -> dict[str, Any]:
    """Descriptive venue-specific opponent-adjusted rates from verified match rows.

    Rows must be newest first and contain goals_for/goals_against, opponent_defence_index,
    opponent_attack_index, source_id and match_date. Index 1 means league average;
    >1 means a stronger opposing unit. This is not a trained match predictor.
    """
    if venue not in VENUES:
        raise AMD292ValidationError("venue must be home or away")
    attack_base = _number(league_attack_baseline, "league_attack_baseline", 0.01)
    defence_base = _number(league_defence_baseline, "league_defence_baseline", 0.01)
    decay = _number(recency_decay, "recency_decay")
    prior = _number(prior_matches, "prior_matches")
    if decay > 1 or not isinstance(minimum_matches, int) or minimum_matches < 1:
        raise AMD292ValidationError("invalid decay or minimum sample target")
    selected = [row for row in matches if row.get("venue") == venue]
    if not selected:
        return {"status": "UNKNOWN_NO_VENUE_MATCHES", "venue": venue, "sample_size": 0,
                "attack_rate": None, "concession_rate": None, "source_ids": [],
                "release_eligible": False}
    attacks, concessions, weights, sources = [], [], [], []
    for index, row in enumerate(selected):
        gf = _number(row.get("goals_for"), "goals_for")
        ga = _number(row.get("goals_against"), "goals_against")
        opp_def = _number(row.get("opponent_defence_index"), "opponent_defence_index", 0.05)
        opp_att = _number(row.get("opponent_attack_index"), "opponent_attack_index", 0.05)
        source, date = row.get("source_id"), row.get("match_date")
        if not isinstance(source, str) or not source.strip() or not isinstance(date, str) or not date.strip():
            raise AMD292ValidationError("each observation needs source_id and match_date")
        attacks.append(gf / opp_def)
        concessions.append(ga / opp_att)
        weights.append(decay ** index)
        sources.append(source)
    mass = sum(weights)
    raw_attack, raw_concession = _weighted_mean(attacks, weights), _weighted_mean(concessions, weights)
    denominator = mass + prior
    attack = (mass * raw_attack + prior * attack_base) / denominator if denominator else raw_attack
    concession = (mass * raw_concession + prior * defence_base) / denominator if denominator else raw_concession
    n = len(selected)
    return {
        "status": "ESTIMATED_OPPONENT_ADJUSTED_DIAGNOSTIC", "venue": venue,
        "sample_size": n, "weighted_sample_mass": mass,
        "attack_rate": attack, "concession_rate": concession,
        "raw_weighted_attack_rate": raw_attack,
        "raw_weighted_concession_rate": raw_concession,
        "league_attack_baseline": attack_base, "league_defence_baseline": defence_base,
        "prior_matches": prior, "recency_decay": decay, "source_ids": sources,
        "minimum_sample_target": minimum_matches, "sample_target_met": n >= minimum_matches,
        "release_eligible": False,
        "limitations": ["diagnostic only; no chronological fitted calibration",
            "opponent indices must be independently estimated from eligible pre-match data",
            "no xG, lineup, player, tactical or event-state effects unless separately evidenced"],
    }


def draw_release_gate(run1: Mapping[str, Any], run2l: Mapping[str, Any],
                      *, calibration: Mapping[str, Any] | None) -> dict[str, Any]:
    """Fail closed for 12 until draw calibration is evidenced on chronological holdout."""
    p1, p2 = validate_1x2(run1), validate_1x2(run2l)
    reasons = []
    required = ("chronological_holdout_id", "sample_size", "draw_brier",
                "draw_log_loss", "calibration_slope")
    if not isinstance(calibration, Mapping):
        reasons.append("DRAW_CALIBRATION_MISSING")
    else:
        missing = [key for key in required if key not in calibration]
        if missing:
            reasons.append("DRAW_CALIBRATION_FIELDS_MISSING:" + ",".join(missing))
        else:
            if _number(calibration["sample_size"], "sample_size", 1) < 100:
                reasons.append("DRAW_CALIBRATION_SAMPLE_TOO_SMALL")
            for key in ("draw_brier", "draw_log_loss", "calibration_slope"):
                _number(calibration[key], key)
            if not str(calibration["chronological_holdout_id"]).strip():
                reasons.append("DRAW_CALIBRATION_HOLDOUT_ID_MISSING")
    return {"status": "PASS" if not reasons else "BLOCKED_NOT_CALIBRATED",
            "reasons": reasons, "run1_draw_probability": p1["X"],
            "run2l_draw_probability": p2["X"], "double_chance_12_authorized": not reasons,
            "policy": "No draw suppression; calibration evidence required before 12 release."}


def build_forecast_manifest(*, fixture_id: str, kickoff_utc: str, cutoff_utc: str,
    run1: Mapping[str, Any], run2l: Mapping[str, Any],
    evidence_ids: Mapping[str, list[str]], feature_payload: Mapping[str, Any],
    model_version: str) -> dict[str, Any]:
    """Build deterministic content-addressed evidence record; persist append-only."""
    if not fixture_id.strip() or not model_version.strip():
        raise AMD292ValidationError("fixture_id and model_version are required")
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    cutoff = datetime.fromisoformat(cutoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None or cutoff.tzinfo is None or cutoff >= kickoff:
        raise AMD292ValidationError("cutoff must be timezone-aware and precede kickoff")
    p1, p2 = validate_1x2(run1), validate_1x2(run2l)
    if not isinstance(evidence_ids, Mapping) or any(
        not isinstance(evidence_ids.get(key), list) or not evidence_ids[key]
        for key in ("Run1", "Run2-L")
    ):
        raise AMD292ValidationError("both runs need non-empty independent evidence ID lists")
    if set(evidence_ids["Run1"]) & set(evidence_ids["Run2-L"]):
        raise AMD292ValidationError("Run1 and Run2-L evidence IDs must be disjoint")
    payload = {
        "contract": "58321", "amendment": "AMD292", "fixture_id": fixture_id,
        "kickoff_utc": kickoff.isoformat(), "cutoff_utc": cutoff.isoformat(),
        "model_version": model_version, "run1": p1, "run2l": p2,
        "evidence_ids": dict(evidence_ids), "features": dict(feature_payload),
        "selection_audit": audit_two_runs(p1, p2),
        "coverage_run1": coverage_probabilities(p1), "coverage_run2l": coverage_probabilities(p2),
    }
    digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
    return {**payload, "sha256": digest, "immutability": "CONTENT_ADDRESSED; persist append-only"}



def _evidenced_rate(metric: Mapping[str, Any], label: str) -> float:
    """Read a [0,1] pre-match behavioral rate with explicit provenance."""
    if not isinstance(metric, Mapping):
        raise AMD292ValidationError(f"{label} evidence is missing")
    value = _number(metric.get("value"), f"{label}.value")
    if value > 1:
        raise AMD292ValidationError(f"{label}.value must be in [0,1]")
    source = metric.get("source_id")
    observed_at = metric.get("observed_at")
    if not isinstance(source, str) or not source.strip():
        raise AMD292ValidationError(f"{label}.source_id is required")
    if not isinstance(observed_at, str) or not observed_at.strip():
        raise AMD292ValidationError(f"{label}.observed_at is required")
    if metric.get("pre_match") is not True:
        raise AMD292ValidationError(f"{label} must be pre-match evidence")
    return value


LEAD_CONTROL_WEIGHTS = {
    "lead_possession_retention": 0.25,
    "lead_territory_control": 0.25,
    "lead_tempo_control": 0.25,
    "lead_opponent_chance_suppression": 0.25,
}


def _evidenced_lead_control_metric(metric: Mapping[str, Any], label: str) -> dict[str, Any]:
    """Validate a lead-state metric with sample, uncertainty and temporal context."""
    if not isinstance(metric, Mapping):
        raise AMD292ValidationError(f"{label} evidence is missing")
    value = _number(metric.get("value"), f"{label}.value")
    if value > 1:
        raise AMD292ValidationError(f"{label}.value must be in [0,1]")
    source = metric.get("source_id")
    observed_at = metric.get("observed_at")
    sample_size = metric.get("sample_size")
    state_context = metric.get("state_context")
    standard_error = _number(metric.get("standard_error"), f"{label}.standard_error")
    if standard_error > 1:
        raise AMD292ValidationError(f"{label}.standard_error must be in [0,1]")
    if not isinstance(source, str) or not source.strip():
        raise AMD292ValidationError(f"{label}.source_id is required")
    if not isinstance(observed_at, str) or not observed_at.strip():
        raise AMD292ValidationError(f"{label}.observed_at is required")
    if metric.get("pre_match") is not True:
        raise AMD292ValidationError(f"{label} must be pre-match evidence")
    if isinstance(sample_size, bool) or not isinstance(sample_size, int) or sample_size < 1:
        raise AMD292ValidationError(f"{label}.sample_size must be a positive integer")
    if state_context != "while_leading":
        raise AMD292ValidationError(f"{label}.state_context must be while_leading")
    return {"value": value, "sample_size": sample_size,
            "standard_error": standard_error, "source_id": source,
            "observed_at": observed_at, "state_context": state_context}


def late_draw_behavior_audit(
    run: Mapping[str, Any], *,
    draw_probability_threshold: float = 0.30,
    draw_acceptance_threshold: float = 0.60,
    late_break_pressure_threshold: float = 0.20,
) -> dict[str, Any]:
    """Audit whether a high-probability draw is likely to be protected late.

    Each team must provide separately sourced pre-match rates:
    draw_acceptance, late_win_intent, late_goal_creation_hazard and
    late_goal_concession_hazard. Attacking capacity is deliberately not used
    as a proxy for late willingness to pursue a win. This is a conservative
    decision guard, not a calibrated probability model.
    """
    p_draw = _number(run.get("draw_probability"), "draw_probability")
    if p_draw > 1:
        raise AMD292ValidationError("draw_probability must be in [0,1]")
    teams = run.get("teams")
    if not isinstance(teams, Mapping) or set(teams) != {"home", "away"}:
        return {"status": "BLOCKED_MISSING_LATE_DRAW_EVIDENCE",
                "release_team_win_as_secondary": False,
                "reason": "BOTH_HOME_AND_AWAY_BEHAVIOR_REQUIRED",
                "calibrated_probability_claim": False}
    parsed: dict[str, dict[str, float]] = {}
    lineage: dict[str, dict[str, str]] = {}
    try:
        for side in ("home", "away"):
            record = teams[side]
            if not isinstance(record, Mapping):
                raise AMD292ValidationError(f"{side} team behavior is missing")
            behavior_keys = ("draw_acceptance", "late_win_intent",
                             "late_goal_creation_hazard", "late_goal_concession_hazard")
            control_keys = ("lead_possession_retention", "lead_territory_control",
                            "lead_tempo_control", "lead_opponent_chance_suppression")
            parsed[side] = {
                key: _evidenced_rate(record.get(key), f"{side}.{key}")
                for key in behavior_keys
            }
            lead_metrics = {
                key: _evidenced_lead_control_metric(record.get(key), f"{side}.{key}")
                for key in control_keys
            }
            parsed[side].update({key: item["value"] for key, item in lead_metrics.items()})
            lineage[side] = {
                key: {
                    "source_id": str(record[key]["source_id"]),
                    "observed_at": str(record[key]["observed_at"]),
                    "sample_size": record[key]["sample_size"],
                    "state_context": record[key]["state_context"],
                    "standard_error": record[key]["standard_error"],
                    "consumed_by": "lead_control_index",
                }
                for key in control_keys
            }
            lineage[side].update({
                key: {"source_id": str(record[key]["source_id"]),
                      "observed_at": str(record[key]["observed_at"]),
                      "consumed_by": "late_draw_behavior_audit"}
                for key in behavior_keys
            })
    except (AMD292ValidationError, TypeError, KeyError) as exc:
        return {"status": "BLOCKED_MISSING_OR_INVALID_LATE_DRAW_EVIDENCE",
                "release_team_win_as_secondary": False, "reason": str(exc),
                "calibrated_probability_claim": False}

    home, away = parsed["home"], parsed["away"]
    home_break = home["late_win_intent"] * home["late_goal_creation_hazard"] * away["late_goal_concession_hazard"]
    away_break = away["late_win_intent"] * away["late_goal_creation_hazard"] * home["late_goal_concession_hazard"]
    late_break_pressure = min(1.0, max(home_break, away_break))
    mutual_draw_acceptance = min(home["draw_acceptance"], away["draw_acceptance"])
    control_keys = tuple(LEAD_CONTROL_WEIGHTS)
    home_lead_control = sum(home[key] * LEAD_CONTROL_WEIGHTS[key] for key in control_keys)
    away_lead_control = sum(away[key] * LEAD_CONTROL_WEIGHTS[key] for key in control_keys)
    home_control_uncertainty_bound = sum(
        LEAD_CONTROL_WEIGHTS[key] * teams["home"][key]["standard_error"] for key in control_keys)
    away_control_uncertainty_bound = sum(
        LEAD_CONTROL_WEIGHTS[key] * teams["away"][key]["standard_error"] for key in control_keys)
    lead_control_sample_sizes = {
        side: {key: teams[side][key]["sample_size"] for key in control_keys}
        for side in ("home", "away")
    }
    lead_control_formula = "LCI = 0.25*possession_retention + 0.25*territory_control + 0.25*tempo_control + 0.25*opponent_chance_suppression"
    lead_control_consumption = {
        "weights": dict(LEAD_CONTROL_WEIGHTS),
        "formula": lead_control_formula,
        "home": {"value": home_lead_control, "uncertainty_upper_bound": home_control_uncertainty_bound,
                 "components_consumed": list(control_keys), "sample_sizes": lead_control_sample_sizes["home"]},
        "away": {"value": away_lead_control, "uncertainty_upper_bound": away_control_uncertainty_bound,
                 "components_consumed": list(control_keys), "sample_sizes": lead_control_sample_sizes["away"]},
        "uncertainty_method": "conservative weighted sum of component standard errors; no independence assumption",
        "status": "CONSUMED_WITH_COMPLETE_LINEAGE",
    }
    protects_draw = (
        p_draw >= draw_probability_threshold
        and mutual_draw_acceptance >= draw_acceptance_threshold
        and late_break_pressure <= late_break_pressure_threshold
    )
    return {
        "status": "DRAW_PROTECTED_AGAINST_UNSUPPORTED_TEAM_WIN" if protects_draw
                  else "LATE_BREAK_PATHWAY_REQUIRES_SEPARATE_RECONCILIATION",
        "draw_probability_input": p_draw,
        "mutual_draw_acceptance": mutual_draw_acceptance,
        "home_late_break_pressure": home_break,
        "away_late_break_pressure": away_break,
        "late_break_pressure": late_break_pressure,
        "home_lead_control_index": home_lead_control,
        "away_lead_control_index": away_lead_control,
        "lead_control_components": list(control_keys),
        "lead_control_index": lead_control_consumption,
        "lead_control_weights": dict(LEAD_CONTROL_WEIGHTS),
        "lead_control_formula": lead_control_formula,
        "release_team_win_as_secondary": False,
        "selection_guard": "PRESERVE_DRAW_AS_SECONDARY" if protects_draw
                          else "REQUIRE_LATE_WIN_PATHWAY_RECONCILIATION",
        "late_break_pathway_detected": late_break_pressure > late_break_pressure_threshold,
        "team_win_requires_reconciliation": True,
        "evidence_lineage": lineage,
        "attacking_strength_used_as_late_win_intent": False,
        "calibrated_probability_claim": False,
        "limitations": ["behavioral rates require independently verified historical pre-match features",
                        "thresholds are conservative guard thresholds, not fitted coefficients",
                        "Run1 and Run2-L must be audited independently"],
    }


def audit_late_draw_behavior_two_runs(
    run1: Mapping[str, Any], run2l: Mapping[str, Any], **thresholds: Any
) -> dict[str, Any]:
    """Apply late-draw guard independently; never transfer or average run evidence."""
    first = late_draw_behavior_audit(run1, **thresholds)
    second = late_draw_behavior_audit(run2l, **thresholds)
    return {
        "Run1": first,
        "Run2-L": second,
        "runs_independent": True,
        "probabilities_averaged": False,
        "team_win_secondary_release_allowed": False,
        "team_win_requires_reconciliation": True,
        "policy": "A team win is never selected merely because both teams have attacking strength; lead-state control and result management must also be evidenced.",
    }
