"""AMD255: bounded 10X evidence recovery and validated estimation workflow.

This orchestrator executes only caller-supplied acquisition/estimation adapters.
It does not pretend to browse or authenticate sources itself. Every attempt is logged.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable, Any, Sequence

@dataclass(frozen=True)
class RecoveryAttempt:
    route: str
    status: str
    detail: str
    payload: Any = None

@dataclass(frozen=True)
class RecoveryResult:
    status: str
    payload: Any
    attempts: tuple[RecoveryAttempt, ...]
    rounds_executed: int
    release_to_engine: bool

class RecoveryContractError(ValueError):
    pass

def _valid_estimate(item: dict) -> bool:
    required = ("value", "method", "evidence_ids", "sample_size", "uncertainty", "validation")
    if not isinstance(item, dict) or any(k not in item or item[k] in (None, "", [], {}) for k in required):
        return False
    if not isinstance(item["evidence_ids"], list) or not item["evidence_ids"]:
        return False
    if not isinstance(item["sample_size"], int) or item["sample_size"] < 1:
        return False
    return bool(item["validation"].get("passed")) if isinstance(item["validation"], dict) else False

def recover_until_valid(*, acquisition_routes: Sequence[tuple[str, Callable[[], Any]]],
                        validator: Callable[[Any], bool],
                        estimator: Callable[[Sequence[RecoveryAttempt]], dict] | None = None,
                        max_rounds: int = 10) -> RecoveryResult:
    """Try every configured route over up to 10 rounds; unresolved never reaches engines."""
    if max_rounds < 1 or max_rounds > 10:
        raise RecoveryContractError("max_rounds must be between 1 and 10")
    if not acquisition_routes:
        raise RecoveryContractError("at least one acquisition route is required")
    attempts: list[RecoveryAttempt] = []
    for round_no in range(1, max_rounds + 1):
        for route, acquire in acquisition_routes:
            try:
                payload = acquire()
                if payload is not None and validator(payload):
                    attempts.append(RecoveryAttempt(route, "REAL_VALID", f"round={round_no}; validator_passed", payload))
                    return RecoveryResult("REAL_VALID", payload, tuple(attempts), round_no, True)
                attempts.append(RecoveryAttempt(route, "UNRESOLVED", f"round={round_no}; absent_or_invalid_payload"))
            except Exception as exc:  # failures are logged, never converted into data
                attempts.append(RecoveryAttempt(route, "ROUTE_ERROR", f"round={round_no}; {type(exc).__name__}: {exc}"))
    if estimator is not None:
        try:
            estimate = estimator(tuple(attempts))
            if _valid_estimate(estimate):
                attempts.append(RecoveryAttempt("evidence_based_estimator", "ESTIMATED_VALID", "method/evidence/sample/uncertainty/validation present", estimate))
                return RecoveryResult("ESTIMATED_VALID", estimate, tuple(attempts), max_rounds, True)
            attempts.append(RecoveryAttempt("evidence_based_estimator", "UNRESOLVED", "estimate failed mandatory evidence/uncertainty/validation contract"))
        except Exception as exc:
            attempts.append(RecoveryAttempt("evidence_based_estimator", "ROUTE_ERROR", f"{type(exc).__name__}: {exc}"))
    return RecoveryResult("UNRESOLVED", None, tuple(attempts), max_rounds, False)