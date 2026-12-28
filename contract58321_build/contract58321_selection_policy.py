"""AMD302 automatic calibration audit and draw-aware selection policy.

Probability calibration is applied only from a registered chronological holdout
record that beats its baseline on BOTH Brier score and log loss. Missing calibration
records never trigger fabricated coefficients; raw probabilities are preserved and
the prediction remains explicitly uncalibrated.
"""
from __future__ import annotations
from datetime import datetime
from math import isfinite, log, exp
from typing import Mapping

CLASSES = ("1", "X", "2")
DRAW_BAND = 0.02


def _normalized(vector: Mapping[str, float]) -> dict[str, float]:
    if not isinstance(vector, Mapping) or set(vector) != set(CLASSES):
        raise ValueError("complete 1/X/2 probability vector required")
    values = {k: float(vector[k]) for k in CLASSES}
    if any(not isfinite(v) or v < 0 for v in values.values()):
        raise ValueError("probabilities must be finite and nonnegative")
    total = sum(values.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError("probabilities must sum to one")
    return {k: v / total for k, v in values.items()}


def select_primary(vector: Mapping[str, float], *, draw_pathway_supported: bool = False,
                   draw_band: float = DRAW_BAND) -> dict:
    """Apply inclusive <=2pp draw-vs-win rule, then supported close-win draw rule."""
    p = _normalized(vector)
    if not isfinite(draw_band) or draw_band < 0:
        raise ValueError("draw_band must be finite and nonnegative")
    d1, d2, d12 = abs(p["1"] - p["X"]), abs(p["2"] - p["X"]), abs(p["1"] - p["2"])
    reasons = []
    # The user's explicit X-vs-either-win rule is unconditional and inclusive.
    if d1 <= draw_band + 1e-12:
        reasons.append("DRAW_WITHIN_2PP_OF_HOME_WIN")
    if d2 <= draw_band + 1e-12:
        reasons.append("DRAW_WITHIN_2PP_OF_AWAY_WIN")
    if reasons:
        selected = "X"
    elif d12 <= draw_band + 1e-12 and draw_pathway_supported:
        selected = "X"
        reasons.append("HOME_AWAY_WITHIN_2PP_AND_DRAW_PATHWAY_SUPPORTED")
    else:
        selected = max(CLASSES, key=lambda c: (p[c], c == "X"))
        reasons.append("HIGHEST_PROBABILITY_CLASS")
    return {
        "selected": selected,
        "probabilities": p,
        "draw_band": draw_band,
        "inclusive_boundary": True,
        "gaps": {"1_vs_X": d1, "2_vs_X": d2, "1_vs_2": d12},
        "draw_pathway_supported": bool(draw_pathway_supported),
        "reasons": reasons,
        "policy_id": "AMD302_DRAW_SELECTION_2PP_V1",
    }


def select_survivor(vector: Mapping[str, float], removed_class: str, *,
                    draw_pathway_supported: bool = False,
                    draw_band: float = DRAW_BAND) -> dict:
    """Hard-zero the first pick, then apply the same draw gate to surviving classes."""
    if removed_class not in CLASSES:
        raise ValueError("removed_class must be 1, X, or 2")
    p = _normalized(vector)
    retained = [c for c in CLASSES if c != removed_class]
    denominator = sum(p[c] for c in retained)
    if denominator <= 0:
        raise ValueError("zero surviving probability mass")
    conditional = {c: (p[c] / denominator if c in retained else 0.0) for c in CLASSES}
    if "X" in retained:
        # X-vs-any surviving win gap <=2pp always selects X.
        candidates = [c for c in retained if c != "X"]
        draw_gap = min(abs(conditional["X"] - conditional[c]) for c in candidates)
        if draw_gap <= draw_band + 1e-12:
            selected = "X"
            reason = "DRAW_WITHIN_2PP_OF_SURVIVING_WIN"
        else:
            selected = max(retained, key=lambda c: (conditional[c], c == "X"))
            reason = "HIGHEST_CONDITIONAL_SURVIVOR"
    else:
        # X has been hard-zeroed and cannot be selected as the second outcome.
        selected = max(retained, key=lambda c: conditional[c])
        reason = "DRAW_REMOVED_BY_RUN1_HARD_ZERO"
    return {
        "removed_class": removed_class,
        "pre_hard_zero": p,
        "surviving_mass": denominator,
        "conditional": conditional,
        "selected": selected,
        "selection_reason": reason,
        "policy_id": "AMD302_DRAW_SELECTION_2PP_V1",
    }




def _score_records(records, temperature: float) -> tuple[float, float]:
    brier = 0.0
    logloss = 0.0
    for row in records:
        p = _normalized(row["probabilities"])
        logits = {c: log(max(p[c], 1e-15)) / temperature for c in CLASSES}
        peak = max(logits.values())
        weights = {c: exp(logits[c] - peak) for c in CLASSES}
        total = sum(weights.values())
        q = {c: weights[c] / total for c in CLASSES}
        actual = row["actual"]
        brier += sum((q[c] - (1.0 if c == actual else 0.0)) ** 2 for c in CLASSES)
        logloss -= log(max(q[actual], 1e-15))
    n = len(records)
    return brier / n, logloss / n


def calibrate_current_vector(vector: Mapping[str, float], records,
                             *, min_train: int = 30, min_holdout: int = 10) -> dict:
    """Fit temperature on earlier settled forecasts; accept only on later holdout.

    Each record must contain forecast_id, issued_at_utc, probabilities, and actual.
    The latest chronological slice is never used for fitting.
    """
    raw = _normalized(vector)
    rows = list(records or [])
    required = ("forecast_id", "issued_at_utc", "probabilities", "actual")
    if any(not isinstance(row, Mapping) or any(k not in row for k in required) for row in rows):
        return {"status": "CALIBRATION_RECORDS_INVALID", "probabilities": raw,
                "raw_probabilities_preserved": True}
    try:
        for row in rows:
            if row["actual"] not in CLASSES:
                raise ValueError("invalid actual class")
            _normalized(row["probabilities"])
            dt = datetime.fromisoformat(str(row["issued_at_utc"]).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                raise ValueError("forecast timestamps must include timezone")
        ids = [str(row["forecast_id"]) for row in rows]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate forecast_id")
        rows.sort(key=lambda row: datetime.fromisoformat(
            str(row["issued_at_utc"]).replace("Z", "+00:00")))
    except (TypeError, ValueError, KeyError):
        return {"status": "CALIBRATION_RECORDS_INVALID", "probabilities": raw,
                "raw_probabilities_preserved": True}
    holdout_n = max(min_holdout, int(round(len(rows) * 0.2)))
    split = len(rows) - holdout_n
    if split < min_train:
        return {"status": "NOT_STATISTICALLY_CALIBRATED",
                "reason": "INSUFFICIENT_CHRONOLOGICAL_SETTLED_FORECASTS",
                "records_n": len(rows), "required_minimum": min_train + min_holdout,
                "probabilities": raw, "raw_probabilities_preserved": True}
    train, holdout = rows[:split], rows[split:]
    baseline_brier, baseline_logloss = _score_records(holdout, 1.0)
    candidates = [0.50 + i * 0.01 for i in range(251)]
    temperature = min(candidates, key=lambda t: _score_records(train, t)[1])
    calibrated_brier, calibrated_logloss = _score_records(holdout, temperature)
    accepted = calibrated_brier < baseline_brier and calibrated_logloss < baseline_logloss
    if not accepted:
        return {
            "status": "CALIBRATOR_REJECTED_HOLDOUT_NOT_BETTER",
            "temperature_candidate": temperature,
            "holdout_n": len(holdout),
            "baseline_brier": baseline_brier, "calibrated_brier": calibrated_brier,
            "baseline_logloss": baseline_logloss, "calibrated_logloss": calibrated_logloss,
            "probabilities": raw, "raw_probabilities_preserved": True,
        }
    logits = {c: log(max(raw[c], 1e-15)) / temperature for c in CLASSES}
    peak = max(logits.values())
    weights = {c: exp(logits[c] - peak) for c in CLASSES}
    total = sum(weights.values())
    calibrated = {c: weights[c] / total for c in CLASSES}
    return {
        "status": "CHRONOLOGICAL_TEMPERATURE_CALIBRATION_ACCEPTED",
        "temperature": temperature, "training_n": len(train), "holdout_n": len(holdout),
        "training_end_utc": train[-1]["issued_at_utc"],
        "holdout_start_utc": holdout[0]["issued_at_utc"],
        "baseline_brier": baseline_brier, "calibrated_brier": calibrated_brier,
        "baseline_logloss": baseline_logloss, "calibrated_logloss": calibrated_logloss,
        "probabilities": calibrated, "raw_probabilities": raw,
        "raw_probabilities_preserved": False,
        "calibration_method": "MULTICLASS_TEMPERATURE_SCALING",
    }


def calibration_readiness(manifest: Mapping | None) -> dict:
    """Audit automatic calibration inputs; the engine fits only on settled chronological records."""
    records = (manifest or {}).get("settled_forecast_records") if isinstance(manifest, Mapping) else None
    if isinstance(records, list) and records:
        return {
            "status": "HISTORICAL_CALIBRATION_FIT_ATTEMPTED_PER_ENGINE_AND_RUN",
            "settled_forecast_record_count": len(records),
            "minimum_training_n": 30,
            "minimum_holdout_n": 10,
            "method": "MULTICLASS_TEMPERATURE_SCALING_WITH_CHRONOLOGICAL_HOLDOUT",
            "acceptance_rule": "Brier AND Log Loss must both improve on later holdout",
            "per_engine_run_results": "SEE selection_policy_audit",
            "no_synthetic_outcomes": True,
        }
    record = (manifest or {}).get("probability_calibration") if isinstance(manifest, Mapping) else None
    if not isinstance(record, Mapping):
        return {
            "status": "NOT_STATISTICALLY_CALIBRATED",
            "attempted": True,
            "reason": "NO_REGISTERED_CHRONOLOGICAL_HOLDOUT_CALIBRATOR",
            "raw_probabilities_preserved": True,
            "calibration_coefficients_fabricated": False,
        }
    required = ("validation_id", "training_end_utc", "holdout_start_utc", "holdout_n",
                "baseline_brier", "calibrated_brier", "baseline_logloss", "calibrated_logloss")
    missing = [k for k in required if k not in record]
    if missing:
        return {"status": "CALIBRATION_RECORD_INCOMPLETE", "missing": missing,
                "raw_probabilities_preserved": True, "calibration_coefficients_fabricated": False}
    try:
        train_end = datetime.fromisoformat(str(record["training_end_utc"]).replace("Z", "+00:00"))
        holdout_start = datetime.fromisoformat(str(record["holdout_start_utc"]).replace("Z", "+00:00"))
        metrics = [float(record[k]) for k in ("baseline_brier", "calibrated_brier",
                                               "baseline_logloss", "calibrated_logloss")]
        valid = (train_end.tzinfo is not None and holdout_start.tzinfo is not None
                 and holdout_start > train_end and int(record["holdout_n"]) > 0
                 and all(isfinite(x) and x >= 0 for x in metrics)
                 and metrics[1] < metrics[0] and metrics[3] < metrics[2])
    except (TypeError, ValueError, OverflowError):
        valid = False
    return {
        "status": "CHRONOLOGICAL_CALIBRATION_EVIDENCE_VALID" if valid else "CALIBRATION_EVIDENCE_REJECTED",
        "validation_id": record.get("validation_id"),
        "raw_probabilities_preserved": True,
        "calibration_coefficients_fabricated": False,
        "note": "A valid holdout record is a prerequisite; this audit does not itself fit or apply a calibration mapping.",
    }
