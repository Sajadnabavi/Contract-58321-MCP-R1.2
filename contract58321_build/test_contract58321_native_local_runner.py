from __future__ import annotations

import pytest

from contract58321_amd371_fusion import collect_eight_vectors\nfrom contract58321_native_local_runner import (
    ENGINE_NAMES,
    NativeRunError,
    _vector,
    assemble_eight_vector_input,
)


def _artifact(label: str, digest: str, evidence: str) -> dict:
    vector = {"1": 0.50, "X": 0.30, "2": 0.20}
    return {
        "run_label": label,
        "input_sha256": digest,
        "evidence_manifest_sha256": evidence,
        "probability_vectors": {name: dict(vector) for name in ENGINE_NAMES},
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
    assert result["fusion_status"].startswith("BLOCKED_")\n    collected = collect_eight_vectors(result)\n    assert len(collected) == 8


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
