from datetime import datetime, timedelta, timezone

import pytest

from contract58321_probability_calibration import (
    CalibrationError, apply_temperature_calibrator, fit_temperature_calibrator,
)


def make_rows(start, n, prefix, *, confident=False):
    rows = []
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    for i in range(n):
        classes = ("1", "X", "2")
        predicted = classes[i % 3]
        if confident:
            # Predicted class is correct 60% of the time, but raw model reports 96%.
            actual = predicted if i % 5 < 3 else classes[(i + 1) % 3]
            probs = {key: (0.96 if key == predicted else 0.02) for key in classes}
        else:
            actual = predicted
            probs = {"1": 0.20, "X": 0.20, "2": 0.20}
            probs[actual] = 0.60
        rows.append({
            "match_id": f"{prefix}-{i}",
            "kickoff_utc": (base + timedelta(days=i)).isoformat(),
            "actual": actual,
            "probabilities": probs,
            "source_id": f"verified-source:{prefix}:{i}",
        })
    return rows


def test_rejects_small_samples_without_fabricating_calibration():
    with pytest.raises(CalibrationError, match="at least 100"):
        fit_temperature_calibrator(
            make_rows("2024-01-01T00:00:00Z", 99, "c"),
            make_rows("2025-01-01T00:00:00Z", 100, "t"),
            run_id="RUN1", base_model_id="model-v1",
        )


def test_rejects_temporal_overlap_and_cross_window_match_leakage():
    cal = make_rows("2024-01-01T00:00:00Z", 100, "c")
    test = make_rows("2024-04-10T00:00:00Z", 100, "t")
    test[0]["kickoff_utc"] = cal[-1]["kickoff_utc"]
    with pytest.raises(CalibrationError, match="strictly after"):
        fit_temperature_calibrator(cal, test, run_id="RUN1", base_model_id="m1")
    test = make_rows("2025-01-01T00:00:00Z", 100, "t")
    test[0]["match_id"] = cal[0]["match_id"]
    with pytest.raises(CalibrationError, match="overlap"):
        fit_temperature_calibrator(cal, test, run_id="RUN1", base_model_id="m1")


def test_requires_source_lineage_all_classes_and_normalized_probabilities():
    rows = make_rows("2024-01-01T00:00:00Z", 100, "c")
    rows[0]["source_id"] = ""
    with pytest.raises(CalibrationError, match="lineage"):
        fit_temperature_calibrator(rows, make_rows("2025-01-01T00:00:00Z", 100, "t"),
                                   run_id="RUN1", base_model_id="m1")
    rows = make_rows("2024-01-01T00:00:00Z", 100, "c")
    rows[0]["probabilities"]["1"] = 0.2
    with pytest.raises(CalibrationError, match="sum to 1"):
        fit_temperature_calibrator(rows, make_rows("2025-01-01T00:00:00Z", 100, "t"),
                                   run_id="RUN1", base_model_id="m1")


def test_fit_and_apply_calibrator_is_bound_to_run_and_base_model():
    cal = make_rows("2023-01-01T00:00:00Z", 150, "c", confident=True)
    test = make_rows("2024-01-01T00:00:00Z", 150, "t", confident=True)
    artifact = fit_temperature_calibrator(cal, test, run_id="RUN1", base_model_id="poisson-v3")
    assert artifact["calibration_n"] == 150
    assert artifact["test_n"] == 150
    assert artifact["acceptance"]["untouched_chronological_test"] is True
    if artifact["status"] == "EXECUTED_VALIDATED_CALIBRATOR":
        result = apply_temperature_calibrator(
            {"1": 0.5, "X": 0.3, "2": 0.2}, artifact,
            run_id="RUN1", base_model_id="poisson-v3",
        )
        assert abs(sum(result.values()) - 1.0) < 1e-12
        with pytest.raises(CalibrationError, match="identity mismatch"):
            apply_temperature_calibrator(
                {"1": 0.5, "X": 0.3, "2": 0.2}, artifact,
                run_id="RUN2L", base_model_id="poisson-v3",
            )
