"""AMD290: connection-independent, dual-run resilience orchestration.

Acquisition and execution failures are isolated per route and per run.
Missing evidence is never converted into zero or a fabricated probability.
Callers supply acquisition, validation, and estimation adapters.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

@dataclass(frozen=True)
class RouteEvent:
    run_id: str
    route: str
    status: str
    detail: str

@dataclass(frozen=True)
class RunOutcome:
    run_id: str
    status: str
    evidence: Any = None
    estimate: Any = None
    uncertainty: Any = None
    errors: tuple[str, ...] = ()

@dataclass(frozen=True)
class ResilienceResult:
    status: str
    run1: RunOutcome
    run2l: RunOutcome
    events: tuple[RouteEvent, ...]
    consistency: Mapping[str, Any] = field(default_factory=dict)
    release_to_prediction: bool = False

def _valid_estimate(value: Any) -> bool:
    if not isinstance(value, dict): return False
    required = ("value", "method", "evidence_ids", "sample_size", "uncertainty", "validation")
    if any(k not in value or value[k] in (None, "", [], {}) for k in required): return False
    if not isinstance(value["evidence_ids"], list) or not value["evidence_ids"]: return False
    if isinstance(value["sample_size"], bool) or not isinstance(value["sample_size"], int) or value["sample_size"] < 1: return False
    return isinstance(value["validation"], dict) and value["validation"].get("passed") is True

def _run_one(run_id: str, routes: Sequence[tuple[str, Callable[[], Any]]], validator: Callable[[Any], bool], estimator: Callable[[str, tuple[RouteEvent, ...]], Any] | None, events: list[RouteEvent]) -> RunOutcome:
    errors: list[str] = []
    run_events: list[RouteEvent] = []
    for name, acquire in routes:
        try:
            candidate = acquire()
            if candidate is not None and validator(candidate):
                event = RouteEvent(run_id, name, "VALID_EVIDENCE", "validator_passed")
                events.append(event)
                run_events.append(event)
                return RunOutcome(run_id, "REAL_EVIDENCE", evidence=candidate, errors=tuple(errors))
            event = RouteEvent(run_id, name, "UNRESOLVED", "absent_or_invalid_payload")
            events.append(event)
            run_events.append(event)
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            errors.append(f"{name}: {msg}")
            event = RouteEvent(run_id, name, "ROUTE_ERROR", msg)
            events.append(event)
            run_events.append(event)
    if estimator is not None:
        try:
            estimate = estimator(run_id, tuple(run_events))
            if _valid_estimate(estimate):
                event = RouteEvent(run_id, "evidence_reconstruction", "VALID_ESTIMATE", "lineage_sample_uncertainty_and_qc_present")
                events.append(event)
                run_events.append(event)
                return RunOutcome(run_id, "EVIDENCE_BASED_ESTIMATE", estimate=estimate, uncertainty=estimate["uncertainty"], errors=tuple(errors))
            event = RouteEvent(run_id, "evidence_reconstruction", "REJECTED", "estimate_did_not_meet_evidence_contract")
            events.append(event)
            run_events.append(event)
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            errors.append(f"evidence_reconstruction: {msg}")
            event = RouteEvent(run_id, "evidence_reconstruction", "ROUTE_ERROR", msg)
            events.append(event)
            run_events.append(event)
    return RunOutcome(run_id, "UNRESOLVED", errors=tuple(errors))

def execute_resilient_dual_run(*, run1_routes: Sequence[tuple[str, Callable[[], Any]]], run2l_routes: Sequence[tuple[str, Callable[[], Any]]], validator: Callable[[Any], bool], estimator: Callable[[str, tuple[RouteEvent, ...]], Any] | None = None, consistency_check: Callable[[RunOutcome, RunOutcome], Mapping[str, Any]] | None = None) -> ResilienceResult:
    """Run both paths independently; no Run1 payload is passed to Run2-L."""
    if not run1_routes or not run2l_routes: raise ValueError("both independent runs require at least one acquisition route")
    events: list[RouteEvent] = []
    run1 = _run_one("RUN1", run1_routes, validator, estimator, events)
    run2l = _run_one("RUN2L", run2l_routes, validator, estimator, events)
    consistency: Mapping[str, Any] = {}
    if consistency_check is not None:
        try: consistency = consistency_check(run1, run2l)
        except Exception as exc: consistency = {"status": "CHECK_ERROR", "detail": f"{type(exc).__name__}: {exc}"}
    states = {run1.status, run2l.status}
    if states == {"REAL_EVIDENCE"}: status = "BOTH_RUNS_REAL_EVIDENCE"
    elif states <= {"REAL_EVIDENCE", "EVIDENCE_BASED_ESTIMATE"}: status = "BOTH_RUNS_SUPPORTED_WITH_ESTIMATION"
    elif "UNRESOLVED" in states: status = "PARTIAL_EVIDENCE_UNRESOLVED_RUN"
    else: status = "PARTIAL_EVIDENCE"
    return ResilienceResult(status, run1, run2l, tuple(events), consistency, "UNRESOLVED" not in states)
