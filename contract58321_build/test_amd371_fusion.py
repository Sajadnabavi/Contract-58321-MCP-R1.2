import pytest

from contract58321_amd371_fusion import (
    ENGINES, RUNS, collect_eight_vectors, fuse_eight_vectors, FusionGateError,
)


def _vectors():
    return {f"{engine}:{run}": {"p1": 0.4, "px": 0.3, "p2": 0.3}
            for engine in ENGINES for run in RUNS}


def _calibration():
    keys = [f"{engine}:{run}" for engine in ENGINES for run in RUNS]
    return {
        "calibration_id": "holdout-test-001",
        "method": "CHRONOLOGICAL_ROLLING_ORIGIN",
        "holdout_start": "2025-01-01",
        "holdout_end": "2025-12-31",
        "holdout_matches": 30,
        "chronological_no_leakage": True,
        "evidence_sha256": "a" * 64,
        "weights": {key: 1 / 8 for key in keys},
        "double_chance_validation": {
            "method": "CHRONOLOGICAL_ROLLING_ORIGIN_TOP_TWO",
            "no_leakage": True,
            "holdout_matches": 500,
            "covered_matches": 470,
            "validation_id": "dc-holdout-test-001",
        },
    }


def test_collects_exactly_eight_independent_engine_run_vectors():
    engines = {}
    for engine in ENGINES:
        engines[engine] = {
            "run1": {"probabilities": {"p1": .4, "px": .3, "p2": .3}},
            "run2l": {"probabilities": {"p1": .2, "px": .5, "p2": .3}},
        }
    vectors = collect_eight_vectors({"engines": engines})
    assert len(vectors) == 8
    assert vectors["native_score_core:run2l"]["px"] == .5


def test_fuses_eight_vectors_only_with_chronological_calibration():
    result = fuse_eight_vectors(_vectors(), _calibration())
    assert result["status"] == "EIGHT_VECTOR_CHRONOLOGICALLY_CALIBRATED_LINEAR_POOL"
    assert result["probabilities"] == pytest.approx({"p1": .4, "px": .3, "p2": .3})
    assert sum(result["weights"].values()) == pytest.approx(1.0)


def test_double_chance_gate_is_connected_and_blocks_weak_excluded_class():
    result = fuse_eight_vectors(_vectors(), _calibration())
    assert result["double_chance"]["status"] == "BLOCKED"
    assert result["double_chance"]["predicted_coverage"] == pytest.approx(.7)


def test_double_chance_gate_releases_only_when_top_two_holdout_is_validated():
    vectors = {key: {"p1": .52, "px": .36, "p2": .12} for key in _vectors()}
    result = fuse_eight_vectors(vectors, _calibration())
    assert result["double_chance"]["status"] == "VALIDATED_TOP_TWO_CANDIDATE"
    assert set(result["double_chance"]["selected_outcomes"]) == {"1", "X"}
    assert result["double_chance"]["holdout_wilson_95_lower_bound"] > .85


def test_double_chance_gate_blocks_weak_chronological_holdout_without_losing_diagnostics():
    calibration = _calibration()
    calibration["double_chance_validation"]["holdout_matches"] = 200
    calibration["double_chance_validation"]["covered_matches"] = 170
    result = fuse_eight_vectors(_vectors(), calibration)
    assert result["double_chance"]["status"] == "BLOCKED"
    assert result["double_chance"]["holdout_wilson_95_lower_bound"] <= 0.85
    assert result["double_chance"]["selected_outcomes"] == []


def test_rejects_missing_or_incomplete_calibration():
    with pytest.raises(FusionGateError):
        fuse_eight_vectors(_vectors(), None)
    bad = _calibration()
    bad["holdout_matches"] = 4
    with pytest.raises(FusionGateError):
        fuse_eight_vectors(_vectors(), bad)


def test_rejects_invalid_vector_and_weight_mass():
    bad_vectors = _vectors()
    bad_vectors["native_score_core:run1"] = {"p1": .4, "px": .4, "p2": .4}
    with pytest.raises(FusionGateError):
        fuse_eight_vectors(bad_vectors, _calibration())
    bad = _calibration()
    bad["weights"]["native_score_core:run1"] = .9
    with pytest.raises(FusionGateError):
        fuse_eight_vectors(_vectors(), bad)


def test_collects_real_four_engine_smoke_output_schema():
    # Synthetic-only execution verifies schema compatibility, not real-match readiness.
    from test_contract58321_verified_execution import VerifiedExecutionTests
    from contract58321_engine import _execute_integrated_engines_unchecked
    fixture = VerifiedExecutionTests()
    output = _execute_integrated_engines_unchecked(**fixture.inputs())
    vectors = collect_eight_vectors(output)
    assert len(vectors) == 8
    assert set(vectors) == {f"{engine}:{run}" for engine in ENGINES for run in RUNS}
