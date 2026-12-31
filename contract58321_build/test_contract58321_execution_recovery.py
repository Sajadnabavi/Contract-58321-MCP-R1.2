import pytest

from contract58321_execution_recovery import (
    EXECUTED,
    SUBSTITUTE_EXECUTED,
    UNEXECUTED_AFTER_RECOVERY,
    ExecutionRecoveryError,
    evaluate_execution_coverage,
)


def record(function_id, status=EXECUTED, **extra):
    base = {
        "function_id": function_id,
        "status": status,
        "method_id": "method-v1",
        "input_hash": "sha256-input",
        "output_hash": "sha256-output",
        "consumer_id": "monte-carlo-engine",
        "evidence_ids": ["evidence-1"],
        "uncertainty": {"class": "VERIFIED_DERIVED", "interval": [0.1, 0.2]},
    }
    base.update(extra)
    return base


def test_all_functions_executed_passes_coverage_but_not_release():
    ids = ["f1", "f2", "f3"]
    result = evaluate_execution_coverage(ids, [record(x) for x in ids], critical_functions=["f1"])
    assert result["coverage_percent"] == 100
    assert result["forecast_release_eligible"] is False


def test_one_unexecuted_of_one_hundred_passes_exact_99_percent():
    ids = [f"f{i}" for i in range(100)]
    rows = [record(x) for x in ids[:-1]]
    rows.append({
        "function_id": ids[-1],
        "status": UNEXECUTED_AFTER_RECOVERY,
        "recovery_attempts": ["native", "alternate-provider", "derived-substitute"],
        "reason": "No traceable evidence remained after recovery.",
    })
    result = evaluate_execution_coverage(ids, rows)
    assert result["coverage_percent"] == 99
    assert result["unexecuted_percent"] == 1
    assert result["unexecuted_function_ids"] == ["f99"]


def test_evidence_backed_substitute_counts_as_covered_but_is_not_misreported():
    result = evaluate_execution_coverage(
        ["goalkeeper_form"],
        [record("goalkeeper_form", SUBSTITUTE_EXECUTED,
                substitute_for="provider-specific-goalkeeper-rating",
                recovery_reason="Recomputed from verified shots-on-target and goals-conceded evidence.")],
    )
    assert result["coverage_percent"] == 100
    assert result["substitute_function_ids"] == ["goalkeeper_form"]
    assert result["executed_function_ids"] == []


def test_more_than_one_percent_unexecuted_is_rejected():
    ids = [f"f{i}" for i in range(100)]
    rows = [record(x) for x in ids[:-2]]
    rows.extend({
        "function_id": x,
        "status": UNEXECUTED_AFTER_RECOVERY,
        "recovery_attempts": ["native", "fallback"],
        "reason": "Unavailable",
    } for x in ids[-2:])
    with pytest.raises(ExecutionRecoveryError, match="below required|exceeds the 1%"):
        evaluate_execution_coverage(ids, rows)


def test_critical_function_can_never_be_unexecuted_even_if_coverage_is_99_percent():
    ids = [f"f{i}" for i in range(100)]
    rows = [record(x) for x in ids[:-1]]
    rows.append({
        "function_id": ids[-1],
        "status": UNEXECUTED_AFTER_RECOVERY,
        "recovery_attempts": ["native", "fallback"],
        "reason": "Unavailable",
    })
    with pytest.raises(ExecutionRecoveryError, match="critical function"):
        evaluate_execution_coverage(ids, rows, critical_functions=[ids[-1]])


def test_substitute_without_evidence_is_rejected():
    item = record("f1", SUBSTITUTE_EXECUTED,
                  substitute_for="missing-engine", recovery_reason="alternative method")
    item["evidence_ids"] = []
    with pytest.raises(ExecutionRecoveryError, match="evidence_ids"):
        evaluate_execution_coverage(["f1"], [item])


def test_missing_recovery_attempts_is_rejected():
    item = {
        "function_id": "f1",
        "status": UNEXECUTED_AFTER_RECOVERY,
        "recovery_attempts": [],
        "reason": "unavailable",
    }
    with pytest.raises(ExecutionRecoveryError, match="recovery attempts"):
        evaluate_execution_coverage(["f1"], [item])


def test_duplicate_function_record_is_rejected():
    with pytest.raises(ExecutionRecoveryError, match="duplicate"):
        evaluate_execution_coverage(["f1"], [record("f1"), record("f1")])
