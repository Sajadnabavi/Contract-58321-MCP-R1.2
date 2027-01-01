"""AMD255: bounded 10X evidence recovery and validated estimation workflow.

This orchestrator executes only caller-supplied acquisition/estimation adapters.
It does not pretend to browse or authenticate sources itself. Every attempt is logged.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable, Any, Sequence, Mapping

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

@dataclass(frozen=True)
class FeatureRecoveryAttempt:
    feature: str
    provider: str
    origin_id: str
    round_number: int
    status: str
    detail: str
    source_id: str | None = None
    payload_sha256: str | None = None


@dataclass(frozen=True)
class FeatureRecoveryResult:
    feature: str
    status: str
    value: Any
    attempts: tuple[FeatureRecoveryAttempt, ...]
    valid_source_ids: tuple[str, ...]
    rounds_executed: int
    release_to_engine: bool


def recover_feature_until_valid(*, feature: str,
                                acquisition_routes: Sequence[tuple[str, str, Callable[[], Any]]],
                                validator: Callable[[Any], bool],
                                max_rounds: int = 10,
                                minimum_valid_sources: int = 2,
                                sleeper: Callable[[float], None] | None = None,
                                backoff_initial_seconds: float = 0.25,
                                backoff_max_seconds: float = 4.0,
                                estimator: Callable[[Sequence[FeatureRecoveryAttempt]], dict] | None = None
                                ) -> FeatureRecoveryResult:
    """Recover one feature across independent origins, retrying and cross-checking.

    Each adapter returns {value, provider, source_id, origin_id,
    retrieved_at_utc, payload_sha256}. UNKNOWN is final only after every
    configured origin has been attempted for every configured round.
    A single valid source is not silently treated as cross-verified.
    """
    import json
    import math
    import time

    if not isinstance(feature, str) or not feature.strip():
        raise RecoveryContractError("feature name is mandatory")
    if not 1 <= max_rounds <= 10:
        raise RecoveryContractError("max_rounds must be between 1 and 10")
    if not isinstance(minimum_valid_sources, int) or isinstance(minimum_valid_sources, bool) or minimum_valid_sources < 1:
        raise RecoveryContractError("minimum_valid_sources must be a positive integer")
    if not acquisition_routes:
        raise RecoveryContractError("at least one feature acquisition route is required")
    if (not math.isfinite(backoff_initial_seconds) or not math.isfinite(backoff_max_seconds)
            or backoff_initial_seconds < 0 or backoff_max_seconds < backoff_initial_seconds):
        raise RecoveryContractError("invalid bounded backoff configuration")
    seen_origins: set[str] = set()
    normalized_routes = []
    for route in acquisition_routes:
        if not isinstance(route, (tuple, list)) or len(route) != 3:
            raise RecoveryContractError("each route must be (provider, origin_id, callable)")
        provider, origin_id, acquire = route
        if not isinstance(provider, str) or not provider.strip() or not isinstance(origin_id, str) or not origin_id.strip() or not callable(acquire):
            raise RecoveryContractError("provider, origin_id and acquisition callable are mandatory")
        if origin_id in seen_origins:
            raise RecoveryContractError("duplicate origin_id in feature route registry")
        seen_origins.add(origin_id)
        normalized_routes.append((provider, origin_id, acquire))
    attempts: list[FeatureRecoveryAttempt] = []
    valid: dict[str, tuple[Any, str]] = {}
    sleep = sleeper or time.sleep
    rounds_executed = 0
    for round_no in range(1, max_rounds + 1):
        rounds_executed = round_no
        for provider, origin_id, acquire in normalized_routes:
            try:
                envelope = acquire()
                if not isinstance(envelope, dict):
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "INVALID_ENVELOPE", "adapter must return a provenance envelope"))
                    continue
                required = ("value", "provider", "source_id", "origin_id", "retrieved_at_utc", "payload_sha256")
                missing = [key for key in required if envelope.get(key) in (None, "")]
                if missing:
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "INVALID_PROVENANCE", "missing " + ",".join(missing)))
                    continue
                if envelope["provider"] != provider or envelope["origin_id"] != origin_id:
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "IDENTITY_MISMATCH", "provider/origin differs from registered route"))
                    continue
                source_id, digest = str(envelope["source_id"]).strip(), str(envelope["payload_sha256"]).lower()
                if not source_id or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "INVALID_PROVENANCE", "source_id must be non-empty and payload_sha256 must be 64 hexadecimal characters", source_id or None, digest or None))
                    continue
                if source_id in {sid for _, sid in valid.values()}:
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "DUPLICATE_SOURCE", "source_id already consumed", source_id, digest))
                    continue
                if validator(envelope["value"]):
                    try:
                        from datetime import datetime
                        ts = datetime.fromisoformat(str(envelope["retrieved_at_utc"]).replace("Z", "+00:00"))
                        if ts.tzinfo is None or ts.utcoffset() is None:
                            raise ValueError("timezone missing")
                    except Exception:
                        attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "INVALID_PROVENANCE", "retrieved_at_utc must be timezone-aware", source_id, digest))
                        continue
                    valid[origin_id] = (envelope["value"], source_id)
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "REAL_VALID", "schema and provenance validated", source_id, digest))
                else:
                    attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "INVALID_VALUE", "feature validator rejected payload", source_id, digest))
            except Exception as exc:
                attempts.append(FeatureRecoveryAttempt(feature, provider, origin_id, round_no, "ROUTE_ERROR", f"{type(exc).__name__}: {exc}"))
        if len(valid) >= minimum_valid_sources:
            serialized = {json.dumps(value, sort_keys=True, separators=(",", ":"), default=str) for value, _ in valid.values()}
            if len(serialized) == 1:
                return FeatureRecoveryResult(feature, "REAL_VALID_CROSSCHECKED", next(iter(valid.values()))[0],
                    tuple(attempts), tuple(source_id for _, source_id in valid.values()), rounds_executed, True)
            # Conflicting providers are retried; never average or choose one silently.
        if round_no < max_rounds:
            delay = min(backoff_max_seconds, backoff_initial_seconds * (2 ** (round_no - 1)))
            if delay > 0:
                sleep(delay)
    if estimator is not None:
        try:
            estimate = estimator(tuple(attempts))
            if _valid_estimate(estimate):
                return FeatureRecoveryResult(feature, "ESTIMATED_VALID", estimate,
                    tuple(attempts), tuple(source_id for _, source_id in valid.values()), rounds_executed, True)
            attempts.append(FeatureRecoveryAttempt(feature, "evidence_based_estimator", "estimator", rounds_executed,
                "ESTIMATE_REJECTED", "estimate failed evidence/sample/uncertainty/validation contract"))
        except Exception as exc:
            attempts.append(FeatureRecoveryAttempt(feature, "evidence_based_estimator", "estimator", rounds_executed,
                "ROUTE_ERROR", f"{type(exc).__name__}: {exc}"))
    status = "CONFLICT_UNRESOLVED" if len(valid) >= minimum_valid_sources else (
        "REAL_VALID_NOT_CROSSCHECKED" if valid else "UNKNOWN_FINAL_AFTER_EXHAUSTIVE_RECOVERY")
    return FeatureRecoveryResult(feature, status, None, tuple(attempts),
        tuple(source_id for _, source_id in valid.values()), rounds_executed, False)


def recover_feature_matrix(*, feature_routes: Mapping[str, Sequence[tuple[str, str, Callable[[], Any]]]],
                           validators: Mapping[str, Callable[[Any], bool]],
                           max_rounds: int = 10,
                           minimum_valid_sources: int = 2,
                           sleeper: Callable[[float], None] | None = None) -> dict[str, FeatureRecoveryResult]:
    """Run independent recovery per feature; one feature failure never stops others."""
    if not isinstance(feature_routes, Mapping) or not feature_routes:
        raise RecoveryContractError("feature_routes must be a non-empty mapping")
    if not isinstance(validators, Mapping) or set(feature_routes) != set(validators):
        raise RecoveryContractError("every feature requires exactly one validator")
    results = {}
    for feature, routes in feature_routes.items():
        results[feature] = recover_feature_until_valid(
            feature=feature, acquisition_routes=routes, validator=validators[feature],
            max_rounds=max_rounds, minimum_valid_sources=minimum_valid_sources,
            sleeper=sleeper)
    return results
