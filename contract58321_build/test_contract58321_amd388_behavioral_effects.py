from hashlib import sha256
import json
import pytest

from contract58321_amd388_behavioral_effects import (
    REQUIRED_FEATURES, BehavioralEffectGateError, apply_behavioral_probability_effects,
)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def fixture():
    features = {}
    schema = {}
    coefficients = {}
    for name in REQUIRED_FEATURES:
        ids = [f"source:{name}"]
        value = 1.0
        features[name] = {"value": value, "status": "VERIFIED_NUMERIC", "source_ids": ids,
                          "feature_sha256": digest({"name": name, "value": value, "source_ids": ids})}
        schema[name] = {"mean": 0.0, "scale": 1.0}
        coefficients[name] = {"p1": 0.0, "px": 0.0, "p2": 0.0}
    coefficients["equalizer_access"]["px"] = 0.8
    return features, {
        "artifact_id": "SYNTHETIC_TEST_ONLY", "method": "CHRONOLOGICAL_ROLLING_ORIGIN_LOG_PROBABILITY",
        "train_end_utc": "2025-01-01T00:00:00Z", "holdout_start_utc": "2025-01-02T00:00:00Z",
        "holdout_end_utc": "2025-12-31T23:59:59Z", "holdout_matches": 100,
        "chronological_no_leakage": True, "evidence_sha256": "a" * 64,
        "feature_schema": schema, "coefficients": coefficients,
        "engine_run_scope": "native_score_core:RUN1",
    }


def test_verified_behavioral_features_change_1x2_percentages():
    features, artifact = fixture()
    base = {"p1": 0.45, "px": 0.25, "p2": 0.30}
    result = apply_behavioral_probability_effects(base, features, artifact,
                                                   run_id="RUN1", engine_id="native_score_core")
    assert result["probabilities"]["px"] > base["px"]
    assert abs(sum(result["probabilities"].values()) - 1.0) < 1e-12
    assert result["status"] == "BEHAVIORAL_STRENGTH_TACTICAL_EFFECTS_NUMERICALLY_CONSUMED"


def test_unknown_feature_fails_closed_not_zero_filled():
    features, artifact = fixture()
    features["lead_protection"]["status"] = "UNKNOWN"
    with pytest.raises(BehavioralEffectGateError):
        apply_behavioral_probability_effects({"p1": .4, "px": .3, "p2": .3}, features, artifact,
                                               run_id="RUN1", engine_id="native_score_core")


def test_wrong_run_or_engine_coefficient_artifact_blocked():
    features, artifact = fixture()
    with pytest.raises(BehavioralEffectGateError):
        apply_behavioral_probability_effects({"p1": .4, "px": .3, "p2": .3}, features, artifact,
                                               run_id="RUN2L", engine_id="native_score_core")


def test_missing_behavioral_component_blocked():
    features, artifact = fixture()
    del features["coach_bench_tactical_response"]
    with pytest.raises(BehavioralEffectGateError):
        apply_behavioral_probability_effects({"p1": .4, "px": .3, "p2": .3}, features, artifact,
                                               run_id="RUN1", engine_id="native_score_core")
