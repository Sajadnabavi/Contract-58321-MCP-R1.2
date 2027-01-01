from __future__ import annotations

import pytest

from contract58321_amd371_fusion import collect_eight_vectors
from contract58321_native import RunConfig
from contract58321_native_local_runner import (
    ENGINE_NAMES,
    NativeRunError,
    _vector,
    _validate_native_lambda_lineage,
    assemble_eight_vector_input,
)


def _artifact(label: str, digest: str, evidence: str) -> dict:
    vector = {"1": 0.50, "X": 0.30, "2": 0.20}
    return {
        "run_label": label,
        "acquisition_id": "acq-" + label,
        "input_sha256": digest,
        "evidence_manifest_sha256": evidence,
        "probability_vectors": {name: dict(vector) for name in ENGINE_NAMES},
        "run_random_seeds": {
            "native_score_core": 10 if label == "RUN1" else 11,
            "event_player_coach_bench_runtime": 20 if label == "RUN1" else 21,
            "stateful_tactical_mc": 30 if label == "RUN1" else 31,
        },
    }


def test_amd371_assembles_exactly_eight_vectors_from_distinct_runs():
    run1 = _artifact("RUN1", "a" * 64, "b" * 64)
    run2l = _artifact("RUN2L", "c" * 64, "d" * 64)

    result = assemble_eight_vector_input(run1, run2l)

    assert result["status"] == "AMD371_EIGHT_VECTORS_ASSEMBLED"
    assert result["vector_count"] == 8
    assert set(result["engines"]) == set(ENGINE_NAMES)
    for engine in ENGINE_NAMES:
        assert result["engines"][engine]["run1"]["vector"] == {"1": .5, "X": .3, "2": .2}
        assert result["engines"][engine]["run2l"]["vector"] == {"1": .5, "X": .3, "2": .2}
    assert result["fusion_status"].startswith("BLOCKED_")
    collected = collect_eight_vectors(result)
    assert len(collected) == 8


@pytest.mark.parametrize("bad", [
    {"1": True, "X": 0.0, "2": 0.0},
    {"1": 0.5, "X": 0.3, "2": 0.3},
    {"1": float("nan"), "X": 0.0, "2": 1.0},
    {"1": -0.1, "X": 0.5, "2": 0.6},
    {"1": 0.5, "X": 0.5},
])
def test_probability_vector_rejects_invalid_values(bad):
    with pytest.raises(NativeRunError):
        _vector(bad, "test")


def test_amd371_refuses_reused_run1_artifacts():
    run1 = _artifact("RUN1", "a" * 64, "b" * 64)
    run2l = _artifact("RUN2L", "a" * 64, "c" * 64)
    with pytest.raises(NativeRunError, match="inputs are identical"):
        assemble_eight_vector_input(run1, run2l)


def test_amd371_refuses_reused_evidence_manifest():
    run1 = _artifact("RUN1", "a" * 64, "b" * 64)
    run2l = _artifact("RUN2L", "c" * 64, "b" * 64)
    with pytest.raises(NativeRunError, match="manifests are identical"):
        assemble_eight_vector_input(run1, run2l)


def test_native_lambdas_require_exact_real_numeric_lineage():
    digest = "a" * 64
    manifest = {
        "sources": [{"source_id": "src-1", "payload_sha256": digest}],
        "evidence_records": [{"record_id": "ev-1", "source_id": "src-1"}],
    }
    lineage = [
        {"engine": "native_score_core", "parameter": "home_lambda", "value": 1.4,
         "status": "VERIFIED_DERIVED", "method": "five_match_goal_rate",
         "unit": "goals_per_90", "evidence_record_ids": ["ev-1"], "source_ids": ["src-1"]},
        {"engine": "native_score_core", "parameter": "away_lambda", "value": 0.9,
         "status": "REAL", "method": "provider_verified_rate",
         "unit": "goals_per_90", "evidence_record_ids": ["ev-1"], "source_ids": ["src-1"]},
    ]
    qc = _validate_native_lambda_lineage(manifest, RunConfig(1.4, 0.9), lineage)
    assert qc["home_lambda"]["value"] == 1.4
    assert qc["away_lambda"]["value"] == 0.9


def test_native_lambdas_reject_lineage_value_not_equal_to_consumed_input():
    manifest = {
        "sources": [{"source_id": "src-1", "payload_sha256": "a" * 64}],
        "evidence_records": [{"record_id": "ev-1", "source_id": "src-1"}],
    }
    lineage = [
        {"engine": "native_score_core", "parameter": "home_lambda", "value": 2.4,
         "status": "REAL", "method": "provider", "unit": "goals_per_90",
         "evidence_record_ids": ["ev-1"], "source_ids": ["src-1"]},
        {"engine": "native_score_core", "parameter": "away_lambda", "value": 0.9,
         "status": "REAL", "method": "provider", "unit": "goals_per_90",
         "evidence_record_ids": ["ev-1"], "source_ids": ["src-1"]},
    ]
    with pytest.raises(NativeRunError, match="does not equal"):
        _validate_native_lambda_lineage(manifest, RunConfig(1.4, 0.9), lineage)


def test_amd371_refuses_reused_cross_run_random_streams():
    run1 = _artifact("RUN1", "a" * 64, "b" * 64)
    run2l = _artifact("RUN2L", "c" * 64, "d" * 64)
    run2l["run_random_seeds"]["native_score_core"] = run1["run_random_seeds"]["native_score_core"]
    with pytest.raises(NativeRunError, match="independent random seeds"):
        assemble_eight_vector_input(run1, run2l)
