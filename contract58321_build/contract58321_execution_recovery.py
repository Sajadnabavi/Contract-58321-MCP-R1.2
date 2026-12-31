"""AMD338 fail-closed 99% execution coverage and evidence-backed recovery gate.

This module audits analytical-function coverage. It never manufactures missing
features and does not by itself authorize forecast release.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping


class ExecutionRecoveryError(ValueError):
    """Raised when execution coverage or evidence lineage is insufficient."""


EXECUTED = "EXECUTED"
SUBSTITUTE_EXECUTED = "SUBSTITUTE_EXECUTED"
UNEXECUTED_AFTER_RECOVERY = "UNEXECUTED_AFTER_RECOVERY"
_ALLOWED = {EXECUTED, SUBSTITUTE_EXECUTED, UNEXECUTED_AFTER_RECOVERY}


@dataclass(frozen=True)
class RecoveryPolicy:
    minimum_coverage: float = 0.99
    maximum_unexecuted_fraction: float = 0.01

    def __post_init__(self) -> None:
        if not 0 < self.minimum_coverage <= 1:
            raise ExecutionRecoveryError("minimum_coverage must be in (0, 1]")
        if not 0 <= self.maximum_unexecuted_fraction < 1:
            raise ExecutionRecoveryError("maximum_unexecuted_fraction must be in [0, 1)")
        if abs(self.minimum_coverage + self.maximum_unexecuted_fraction - 1.0) > 1e-12:
            raise ExecutionRecoveryError("coverage and unexecuted limits must be complementary")


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def evaluate_execution_coverage(
    required_functions: Iterable[str],
    records: Iterable[Mapping[str, Any]],
    *,
    critical_functions: Iterable[str] = (),
    policy: RecoveryPolicy = RecoveryPolicy(),
) -> dict[str, Any]:
    """Evaluate every required function with evidence-backed substitute support.

    Each record has function_id and status. Executed/substitute records require
    method_id, input_hash, output_hash, consumer_id, evidence_ids and uncertainty.
    Substitute records additionally require substitute_for and recovery_reason.
    Unexecuted records require a non-empty recovery_attempts list and reason.
    """
    required = list(required_functions)
    if not required or any(not _nonempty(x) for x in required):
        raise ExecutionRecoveryError("required_functions must be a non-empty list of IDs")
    if len(set(required)) != len(required):
        raise ExecutionRecoveryError("required function IDs must be unique")

    critical = set(critical_functions)
    if not critical.issubset(set(required)):
        raise ExecutionRecoveryError("critical_functions must be included in required_functions")

    by_id: dict[str, Mapping[str, Any]] = {}
    for record in records:
        if not isinstance(record, Mapping):
            raise ExecutionRecoveryError("every execution record must be a mapping")
        function_id = record.get("function_id")
        if not _nonempty(function_id) or function_id not in required:
            raise ExecutionRecoveryError("execution record references an unknown function")
        if function_id in by_id:
            raise ExecutionRecoveryError(f"duplicate execution record: {function_id}")
        status = record.get("status")
        if status not in _ALLOWED:
            raise ExecutionRecoveryError(f"invalid execution status for {function_id}")
        by_id[function_id] = record

    missing_records = [x for x in required if x not in by_id]
    if missing_records:
        raise ExecutionRecoveryError("missing execution records: " + ", ".join(missing_records))

    executed: list[str] = []
    substituted: list[str] = []
    unexecuted: list[str] = []
    for function_id in required:
        record = by_id[function_id]
        status = record["status"]
        if status == UNEXECUTED_AFTER_RECOVERY:
            if function_id in critical:
                raise ExecutionRecoveryError(f"critical function cannot be unexecuted: {function_id}")
            attempts = record.get("recovery_attempts")
            if not isinstance(attempts, list) or not attempts or any(not _nonempty(x) for x in attempts):
                raise ExecutionRecoveryError(f"{function_id}: recovery attempts must be explicitly recorded")
            if not _nonempty(record.get("reason")):
                raise ExecutionRecoveryError(f"{function_id}: unexecuted reason is required")
            unexecuted.append(function_id)
            continue

        required_fields = ("method_id", "input_hash", "output_hash", "consumer_id")
        for field in required_fields:
            if not _nonempty(record.get(field)):
                raise ExecutionRecoveryError(f"{function_id}: missing {field}")
        evidence_ids = record.get("evidence_ids")
        if not isinstance(evidence_ids, list) or not evidence_ids or any(not _nonempty(x) for x in evidence_ids):
            raise ExecutionRecoveryError(f"{function_id}: evidence_ids must be non-empty and traceable")
        if "uncertainty" not in record or record["uncertainty"] is None:
            raise ExecutionRecoveryError(f"{function_id}: uncertainty must be explicit")
        if status == SUBSTITUTE_EXECUTED:
            if not _nonempty(record.get("substitute_for")):
                raise ExecutionRecoveryError(f"{function_id}: substitute_for must name the unavailable component")
            if not _nonempty(record.get("recovery_reason")):
                raise ExecutionRecoveryError(f"{function_id}: recovery_reason is required")
            substituted.append(function_id)
        else:
            executed.append(function_id)

    total = len(required)
    covered = len(executed) + len(substituted)
    coverage = covered / total
    unexecuted_fraction = len(unexecuted) / total
    if coverage + 1e-12 < policy.minimum_coverage:
        raise ExecutionRecoveryError(
            f"execution coverage {coverage:.6%} is below required {policy.minimum_coverage:.6%}"
        )
    if unexecuted_fraction - 1e-12 > policy.maximum_unexecuted_fraction:
        raise ExecutionRecoveryError("unexecuted function fraction exceeds the 1% limit")

    return {
        "contract": "58321",
        "amendment": "AMD338",
        "status": "COVERAGE_GATE_PASSED",
        "total_required_functions": total,
        "executed_count": len(executed),
        "substitute_executed_count": len(substituted),
        "unexecuted_count": len(unexecuted),
        "coverage_ratio": coverage,
        "coverage_percent": round(coverage * 100, 6),
        "unexecuted_percent": round(unexecuted_fraction * 100, 6),
        "executed_function_ids": executed,
        "substitute_function_ids": substituted,
        "unexecuted_function_ids": unexecuted,
        "critical_functions_all_covered": True,
        "forecast_release_eligible": False,
        "release_note": (
            "Coverage is only one prerequisite. Existing T-10, independent Run1/Run2-L, "
            "calibration, numerical-consumption, provenance, freeze/postmortem, and release gates remain mandatory."
        ),
    }
