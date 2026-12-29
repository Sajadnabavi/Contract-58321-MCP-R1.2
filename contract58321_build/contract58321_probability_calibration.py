"""AMD336: leakage-safe multiclass probability calibration.

Fit temperature scaling on a dedicated chronological calibration window and
evaluate it once on a later untouched test window. This module deliberately
refuses small, incomplete, temporally unordered, or single-class samples.
It does not train a football model or manufacture calibration observations.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from typing import Any, Mapping, Sequence

CLASSES = ("1", "X", "2")
MIN_CALIBRATION = 100
MIN_TEST = 100


class CalibrationError(ValueError):
    """Invalid or insufficient calibration evidence."""


def _utc(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CalibrationError("timestamp must be ISO-8601")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CalibrationError("invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise CalibrationError("timestamp must be timezone-aware")
    return dt.astimezone(timezone.utc)


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return sha256(raw).hexdigest()


def _validate_rows(rows: Sequence[Mapping[str, Any]], *, name: str,
                   minimum: int) -> list[dict[str, Any]]:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise CalibrationError(f"{name} must be a sequence")
    if len(rows) < minimum:
        raise CalibrationError(f"{name} requires at least {minimum} rows; got {len(rows)}")
    out = []
    seen = set()
    previous = None
    class_counts = {key: 0 for key in CLASSES}
    for raw in rows:
        if not isinstance(raw, Mapping):
            raise CalibrationError(f"{name} contains a non-mapping row")
        required = ("match_id", "kickoff_utc", "actual", "probabilities", "source_id")
        if any(key not in raw for key in required):
            raise CalibrationError(f"{name} row is missing match, timestamp, outcome, probabilities, or source lineage")
        match_id = str(raw["match_id"]).strip()
        source_id = str(raw["source_id"]).strip()
        if not match_id or not source_id or match_id in seen:
            raise CalibrationError(f"{name} has empty/duplicate match IDs or missing source lineage")
        when = _utc(raw["kickoff_utc"])
        if previous is not None and when < previous:
            raise CalibrationError(f"{name} rows must be chronological oldest-first")
        previous = when
        actual = str(raw["actual"])
        if actual not in CLASSES:
            raise CalibrationError(f"{name} actual outcome must be 1/X/2")
        probs = raw["probabilities"]
        if not isinstance(probs, Mapping) or any(key not in probs for key in CLASSES):
            raise CalibrationError(f"{name} probability vector must contain 1/X/2")
        vector = {}
        for key in CLASSES:
            value = probs[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise CalibrationError(f"{name} probabilities must be numeric")
            value = float(value)
            if not math.isfinite(value) or value <= 0.0 or value >= 1.0:
                raise CalibrationError(f"{name} probabilities must be finite and strictly between 0 and 1")
            vector[key] = value
        total = sum(vector.values())
        if abs(total - 1.0) > 1e-6:
            raise CalibrationError(f"{name} probability vector must sum to 1 (got {total})")
        seen.add(match_id)
        class_counts[actual] += 1
        out.append({**dict(raw), "match_id": match_id, "source_id": source_id,
                    "kickoff_utc": when.isoformat(), "actual": actual,
                    "probabilities": vector})
    if any(class_counts[key] < 10 for key in CLASSES):
        raise CalibrationError(f"{name} requires at least 10 examples of each outcome; counts={class_counts}")
    return out


def _validate_probability_vector(probabilities: Mapping[str, Any]) -> dict[str, float]:
    if not isinstance(probabilities, Mapping) or any(key not in probabilities for key in CLASSES):
        raise CalibrationError("probability vector must contain 1/X/2")
    vector = {}
    for key in CLASSES:
        value = probabilities[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise CalibrationError("probabilities must be numeric")
        value = float(value)
        if not math.isfinite(value) or value <= 0.0 or value >= 1.0:
            raise CalibrationError("probabilities must be finite and strictly between 0 and 1")
        vector[key] = value
    if abs(sum(vector.values()) - 1.0) > 1e-6:
        raise CalibrationError("probability vector must sum to 1")
    return vector


def _softmax_temperature(probabilities: Mapping[str, float], temperature: float) -> dict[str, float]:
    if not math.isfinite(temperature) or temperature <= 0:
        raise CalibrationError("temperature must be finite and positive")
    logits = [math.log(float(probabilities[key])) / temperature for key in CLASSES]
    peak = max(logits)
    exp = [math.exp(value - peak) for value in logits]
    total = sum(exp)
    return {key: exp[i] / total for i, key in enumerate(CLASSES)}


def _logloss(rows: Sequence[Mapping[str, Any]], temperature: float) -> float:
    return sum(
        -math.log(max(_softmax_temperature(row["probabilities"], temperature)[row["actual"]], 1e-15))
        for row in rows
    ) / len(rows)


def _brier(rows: Sequence[Mapping[str, Any]], temperature: float) -> float:
    values = []
    for row in rows:
        p = _softmax_temperature(row["probabilities"], temperature)
        values.append(sum((p[key] - (1.0 if key == row["actual"] else 0.0)) ** 2 for key in CLASSES))
    return sum(values) / len(values)


def _ece(rows: Sequence[Mapping[str, Any]], temperature: float, bins: int = 10) -> float:
    # Classwise one-vs-rest expected calibration error, macro-averaged.
    class_errors = []
    for key in CLASSES:
        buckets = [[] for _ in range(bins)]
        for row in rows:
            p = _softmax_temperature(row["probabilities"], temperature)[key]
            index = min(bins - 1, int(p * bins))
            buckets[index].append((p, 1.0 if row["actual"] == key else 0.0))
        error = 0.0
        for bucket in buckets:
            if bucket:
                confidence = sum(x[0] for x in bucket) / len(bucket)
                frequency = sum(x[1] for x in bucket) / len(bucket)
                error += len(bucket) / len(rows) * abs(confidence - frequency)
        class_errors.append(error)
    return sum(class_errors) / len(class_errors)


def _fit_temperature(rows: Sequence[Mapping[str, Any]]) -> float:
    # Golden-section search on log(T); bounded to avoid extreme over/under-confidence.
    lo, hi = math.log(0.1), math.log(10.0)
    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    x1, x2 = hi - ratio * (hi - lo), lo + ratio * (hi - lo)
    f1, f2 = _logloss(rows, math.exp(x1)), _logloss(rows, math.exp(x2))
    for _ in range(160):
        if f1 <= f2:
            hi, x2, f2 = x2, x1, f1
            x1 = hi - ratio * (hi - lo)
            f1 = _logloss(rows, math.exp(x1))
        else:
            lo, x1, f1 = x1, x2, f2
            x2 = lo + ratio * (hi - lo)
            f2 = _logloss(rows, math.exp(x2))
    return math.exp((lo + hi) / 2.0)


def fit_temperature_calibrator(
    calibration_rows: Sequence[Mapping[str, Any]],
    test_rows: Sequence[Mapping[str, Any]],
    *,
    run_id: str,
    base_model_id: str,
) -> dict[str, Any]:
    """Fit on calibration rows; authorize only after later untouched test improves."""
    if run_id not in ("RUN1", "RUN2L"):
        raise CalibrationError("run_id must be RUN1 or RUN2L")
    if not isinstance(base_model_id, str) or not base_model_id.strip():
        raise CalibrationError("base_model_id is required")
    calibration = _validate_rows(calibration_rows, name="calibration", minimum=MIN_CALIBRATION)
    test = _validate_rows(test_rows, name="test", minimum=MIN_TEST)
    cal_ids = {row["match_id"] for row in calibration}
    test_ids = {row["match_id"] for row in test}
    if cal_ids & test_ids:
        raise CalibrationError("calibration and test match IDs overlap")
    if _utc(calibration[-1]["kickoff_utc"]) >= _utc(test[0]["kickoff_utc"]):
        raise CalibrationError("test window must begin strictly after calibration window ends")
    temperature = _fit_temperature(calibration)
    raw = {"logloss": _logloss(test, 1.0), "brier": _brier(test, 1.0), "ece": _ece(test, 1.0)}
    calibrated = {
        "logloss": _logloss(test, temperature),
        "brier": _brier(test, temperature),
        "ece": _ece(test, temperature),
    }
    # Do not authorize a calibrator that fails the untouched test. A tiny numerical
    # Brier tolerance avoids rejecting equal results due to floating-point noise.
    accepted = calibrated["logloss"] < raw["logloss"] and calibrated["brier"] <= raw["brier"] + 1e-9
    return {
        "status": "EXECUTED_VALIDATED_CALIBRATOR" if accepted else "BLOCKED_CALIBRATOR_FAILED_UNTOUCHED_TEST",
        "run_id": run_id,
        "method": "three-class temperature scaling; scalar fitted by bounded golden-section minimization of calibration-window log loss",
        "base_model_id": base_model_id,
        "calibrator_id": f"AMD336-TEMP-{run_id}-{_digest({'base':base_model_id,'cal':sorted(cal_ids),'test':sorted(test_ids),'temperature':temperature})[:16]}",
        "temperature": temperature,
        "calibration_n": len(calibration),
        "test_n": len(test),
        "calibration_start_utc": calibration[0]["kickoff_utc"],
        "calibration_end_utc": calibration[-1]["kickoff_utc"],
        "test_start_utc": test[0]["kickoff_utc"],
        "test_end_utc": test[-1]["kickoff_utc"],
        "raw_test_metrics": raw,
        "calibrated_test_metrics": calibrated,
        "acceptance": {
            "logloss_improved": calibrated["logloss"] < raw["logloss"],
            "brier_not_worse": calibrated["brier"] <= raw["brier"] + 1e-9,
            "untouched_chronological_test": True,
        },
        "calibration_match_ids_sha256": _digest(sorted(cal_ids)),
        "test_match_ids_sha256": _digest(sorted(test_ids)),
        "calibration_source_ids_sha256": _digest(sorted(row["source_id"] for row in calibration)),
        "test_source_ids_sha256": _digest(sorted(row["source_id"] for row in test)),
        "forecast_effect_status": "ELIGIBLE_FOR_EXPLICIT_RUNTIME_APPLICATION" if accepted else "NOT_APPLIED",
        "warning": "Calibration is valid only for this base model, run scope, data regime and documented test window; monitor drift and recalibrate chronologically.",
    }


def apply_temperature_calibrator(probabilities: Mapping[str, float],
                                  artifact: Mapping[str, Any], *,
                                  run_id: str, base_model_id: str) -> dict[str, float]:
    """Apply only an accepted calibrator to the exact matching model and run."""
    if artifact.get("status") != "EXECUTED_VALIDATED_CALIBRATOR":
        raise CalibrationError("calibrator is not validated")
    if artifact.get("run_id") != run_id or artifact.get("base_model_id") != base_model_id:
        raise CalibrationError("calibrator/run/model identity mismatch")
    checked = _validate_probability_vector(probabilities)
    return _softmax_temperature(checked, float(artifact["temperature"]))
