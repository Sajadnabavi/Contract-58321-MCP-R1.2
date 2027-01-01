"""Contract 58321 R5.41 in-environment execution orchestrator.

Calls each registered numerical engine with caller-supplied, provenance-validated
inputs. It deliberately does not blend uncalibrated engines or invent missing data.
"""
from __future__ import annotations
from dataclasses import asdict
from typing import Sequence
import hashlib, json
from contract58321_evidence import validate_match_evidence, EvidenceGateError
from contract58321_amd371_fusion import collect_eight_vectors, fuse_eight_vectors, FusionGateError

from contract58321_native import (
    RunConfig, score_distribution, select_run1 as select_native_run1,
    run2_hard_zero as native_run2_hard_zero, validate_distribution,
    independent_run_manifest,
)
from contract58321_pathways import (
    PathwaySignal, _run as execute_pathway_run,
    run2_hard_zero_from_vector,
)
from contract58321_runtime import EventModel, simulate_event_pathway, select_run1_class
from contract58321_stateful import MatchConfig, run_stateful_mc, run2l_three_class_then_hard_zero


ENGINE_NAMES = (
    "native_score_core", "scoring_conceding_pathways",
    "event_player_coach_bench_runtime", "stateful_tactical_mc",
)


def _canonical_payload_hash(value) -> str:
    """Use the exact canonicalization contract shared by the MCP bridge."""
    if hasattr(value, "__dataclass_fields__"):
        value = asdict(value)
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _engine_payloads(*, native_run1, native_run2l, pathway_run1,
                     pathway_run1_signals, pathway_run2l, pathway_run2l_signals,
                     event_run1, event_run2l, stateful_run1, stateful_run2l) -> dict:
    return {
        "native_score_core": {"run1": native_run1, "run2l": native_run2l},
        "scoring_conceding_pathways": {
            "run1": {"config": pathway_run1, "signals": list(pathway_run1_signals)},
            "run2l": {"config": pathway_run2l, "signals": list(pathway_run2l_signals)},
        },
        "event_player_coach_bench_runtime": {"run1": event_run1, "run2l": event_run2l},
        "stateful_tactical_mc": {"run1": stateful_run1, "run2l": stateful_run2l},
    }


def _validate_engine_input_bindings(manifest: dict, payloads: dict) -> dict:
    """Enforce input/evidence binding at the public engine boundary, not only MCP."""
    bindings = manifest.get("engine_input_bindings")
    consumers = manifest.get("engine_consumers")
    if not isinstance(bindings, dict) or set(bindings) != set(ENGINE_NAMES):
        raise EvidenceGateError("engine_input_bindings must bind all four numerical engines")
    if not isinstance(consumers, dict) or set(consumers) != set(ENGINE_NAMES):
        raise EvidenceGateError("engine_consumers must name all four numerical engine evidence sets")
    checked = {}
    for name in ENGINE_NAMES:
        binding = bindings[name]
        expected_keys = {"run1_sha256", "run2l_sha256",
                         "run1_evidence_record_ids", "run2l_evidence_record_ids"}
        if not isinstance(binding, dict) or set(binding) != expected_keys:
            raise EvidenceGateError(f"{name}: malformed engine input binding")
        allowed = consumers[name]
        if not isinstance(allowed, list) or not allowed or len(set(allowed)) != len(allowed):
            raise EvidenceGateError(f"{name}: evidence consumer IDs must be a non-empty unique list")
        for run in ("run1", "run2l"):
            digest_key = f"{run}_sha256"
            ids_key = f"{run}_evidence_record_ids"
            actual_digest = _canonical_payload_hash(payloads[name][run])
            if binding[digest_key] != actual_digest:
                raise EvidenceGateError(f"{name}:{run}: payload hash does not match the evidence manifest")
            ids = binding[ids_key]
            if not isinstance(ids, list) or not ids or not set(ids).issubset(set(allowed)):
                raise EvidenceGateError(f"{name}:{run}: evidence IDs are missing or not assigned to this consumer")
        checked[name] = {"run1_sha256": binding["run1_sha256"],
                         "run2l_sha256": binding["run2l_sha256"],
                         "run1_evidence_record_ids": list(binding["run1_evidence_record_ids"]),
                         "run2l_evidence_record_ids": list(binding["run2l_evidence_record_ids"])}
    return {"status": "ALL_FOUR_ENGINE_INPUTS_BOUND", "engines": checked}


def _validate_engine_source_links(manifest: dict, pathway_run1_signals,
                                  pathway_run2l_signals, event_run1, event_run2l,
                                  stateful_run1, stateful_run2l) -> None:
    """Verify every model-side source reference resolves to the accepted source ledger."""
    ledger = manifest.get("sources") or []
    source_map = {row.get("source_id"): row for row in ledger
                  if isinstance(row, dict) and row.get("source_id")}
    for signal in (*pathway_run1_signals, *pathway_run2l_signals):
        source = source_map.get(signal.source_id)
        if not source or source.get("url") != signal.source_url:
            raise EvidenceGateError(f"pathway signal source {signal.source_id} is not in the evidence ledger")
    for model in (event_run1, event_run2l):
        for profile in (model.home, model.away):
            for value in (profile.access_per90, profile.chance_quality,
                          profile.conversion_multiplier, profile.prevention):
                source = source_map.get(value.source_id)
                if not source or source.get("url") != value.source_url:
                    raise EvidenceGateError(f"event runtime source {value.source_id} is not in the evidence ledger")
        for intervention in model.interventions:
            source = source_map.get(intervention.source_id)
            if not source or source.get("url") != intervention.source_url:
                raise EvidenceGateError(f"event intervention source {intervention.source_id} is not in the evidence ledger")
    for config in (stateful_run1, stateful_run2l):
        for item in (*config.effects, *config.interventions):
            if item.source_id not in source_map:
                raise EvidenceGateError(f"stateful source {item.source_id} is not in the evidence ledger")


def _probability_vector_valid(vector, tolerance: float = 1e-6) -> bool:
    """Validate a complete 1/X/2 probability vector from its actual numeric values."""
    from math import isfinite
    if not isinstance(vector, dict) or set(vector) != {"1", "X", "2"}:
        return False
    try:
        values = [float(vector[key]) for key in ("1", "X", "2")]
    except (TypeError, ValueError, OverflowError):
        return False
    return all(isfinite(value) and 0.0 <= value <= 1.0 for value in values) and abs(sum(values) - 1.0) <= tolerance


def _execute_integrated_engines_unchecked(*, native_run1: RunConfig, native_run2l: RunConfig,
        pathway_run1: RunConfig, pathway_run1_signals: Sequence[PathwaySignal],
        pathway_run2l: RunConfig, pathway_run2l_signals: Sequence[PathwaySignal],
        event_run1: EventModel, event_run2l: EventModel,
        stateful_run1: MatchConfig, stateful_run2l: MatchConfig) -> dict:
    """Execute Run1 completely, freeze its outputs, then execute fresh Run2-L inputs.

    This function fixes the previous paired-call ordering defect: no Run2-L
    numerical engine is invoked until all four Run1 engine outputs have passed
    vector QC and the Run1 freeze fingerprint has been constructed.

    Important boundary: all typed inputs are still supplied by the caller before
    this function starts. This proves sequential numerical execution, NOT fresh
    Run2-L evidence acquisition or the full acquire->postmortem coordinator.
    """
    events = []

    # ---------------------------- RUN1 -------------------------------------
    native1_dist = score_distribution(
        native_run1.home_lambda, native_run1.away_lambda,
        native_run1.max_goals, native_run1.tail_tolerance)
    native1_pick = select_native_run1(native1_dist, tail_tolerance=native_run1.tail_tolerance)
    native1 = {
        "distribution": asdict(native1_dist), "selected": native1_pick,
        "manifest": independent_run_manifest("RUN1", native_run1, native1_dist),
        "qc": validate_distribution(native1_dist),
    }
    events.append("RUN1_NATIVE_SCORE_CORE_EXECUTED")

    pathway1 = execute_pathway_run("RUN1", pathway_run1, pathway_run1_signals)
    events.append("RUN1_SCORING_CONCEDING_PATHWAYS_EXECUTED")

    event1 = simulate_event_pathway(event_run1)
    event1 = {**event1, "selected": select_run1_class(event1["probabilities"])}
    events.append("RUN1_EVENT_PLAYER_COACH_BENCH_RUNTIME_EXECUTED")

    state1 = run_stateful_mc(stateful_run1)
    state1 = {**state1, "selected": select_run1_class(state1["probabilities"])}
    events.append("RUN1_STATEFUL_TACTICAL_MC_EXECUTED")

    run1_vectors = {
        "native_score_core": {
            "1": native1_dist.vector()["1"], "X": native1_dist.vector()["X"],
            "2": native1_dist.vector()["2"]},
        "scoring_conceding_pathways": dict(pathway1["vector"]),
        "event_player_coach_bench_runtime": dict(event1["probabilities"]),
        "stateful_tactical_mc": dict(state1["probabilities"]),
    }
    for name, vector in run1_vectors.items():
        if set(vector) != {"1", "X", "2"} or any(
            not __import__("math").isfinite(float(v)) or float(v) < 0 for v in vector.values()
        ) or abs(sum(float(v) for v in vector.values()) - 1.0) > 1e-6:
            raise ArithmeticError(f"RUN1 {name} probability vector failed QC")

    run1_freeze_payload = {
        "run": "RUN1",
        "vectors": run1_vectors,
        "selected_classes": {
            "native_score_core": native1_pick,
            "scoring_conceding_pathways": pathway1["selected"],
            "event_player_coach_bench_runtime": event1["selected"],
            "stateful_tactical_mc": state1["selected"],
        },
        "input_fingerprints": {
            "native_score_core": native1["manifest"]["derived_fingerprint"],
            "scoring_conceding_pathways": pathway1["manifest"]["fingerprint"],
            "event_player_coach_bench_runtime": event1["input_fingerprint"],
            "stateful_tactical_mc": _canonical_payload_hash(stateful_run1),
        },
    }
    run1_freeze = {
        **run1_freeze_payload,
        "freeze_sha256": _canonical_payload_hash(run1_freeze_payload),
        "status": "RUN1_ALL_FOUR_ENGINE_OUTPUTS_QC_PASSED_FROZEN",
    }
    events.append("RUN1_ALL_FOUR_ENGINE_VECTORS_QC_PASSED")
    events.append("RUN1_FREEZE_CREATED_BEFORE_ANY_RUN2L_ENGINE_CALL")

    # ---------------------------- RUN2-L -----------------------------------
    # These calls are deliberately below the freeze boundary.
    native2_dist = score_distribution(
        native_run2l.home_lambda, native_run2l.away_lambda,
        native_run2l.max_goals, native_run2l.tail_tolerance)
    _ = select_native_run1(native2_dist, tail_tolerance=native_run2l.tail_tolerance)
    native2_hz = native_run2_hard_zero(native2_dist, native1_pick)
    native2 = {
        "distribution": asdict(native2_dist), "hard_zero": native2_hz,
        "manifest": independent_run_manifest("RUN2L", native_run2l, native2_dist),
        "qc": validate_distribution(native2_dist),
    }
    events.append("RUN2L_NATIVE_SCORE_CORE_EXECUTED")

    pathway2 = execute_pathway_run("RUN2L_PRE_HARD_ZERO", pathway_run2l, pathway_run2l_signals)
    pathway2_hz = run2_hard_zero_from_vector(pathway2["vector"], pathway1["selected"])
    pathway2 = {**pathway2, "hard_zero": pathway2_hz}
    events.append("RUN2L_SCORING_CONCEDING_PATHWAYS_EXECUTED")

    event2 = simulate_event_pathway(event_run2l)
    event2_raw = dict(event2["probabilities"])
    event2_removed = event1["selected"]
    event2_retained = [c for c in ("1", "X", "2") if c != event2_removed]
    event2_mass = sum(event2_raw[c] for c in event2_retained)
    if event2_mass <= 0:
        raise ArithmeticError("RUN2L event runtime has zero probability mass after Run1 Hard-Zero")
    event2_conditional = {
        c: (event2_raw[c] / event2_mass if c in event2_retained else 0.0)
        for c in ("1", "X", "2")
    }
    event2 = {
        **event2, "pre_hard_zero": event2_raw,
        "removed_run1_class": event2_removed,
        "conditional_after_hard_zero": event2_conditional,
        "selected_survivor": max(event2_retained, key=lambda c: (event2_conditional[c], c == "X")),
        "selection_tie_break": "EXACT_TIE_PREFERS_DRAW_WHEN_RETAINED",
    }
    events.append("RUN2L_EVENT_PLAYER_COACH_BENCH_RUNTIME_EXECUTED")

    state2 = run_stateful_mc(stateful_run2l)
    state2_hz = run2l_three_class_then_hard_zero(state2["probabilities"], state1["selected"])
    events.append("RUN2L_STATEFUL_TACTICAL_MC_EXECUTED")

    run2l_vectors = {
        "native_score_core": {
            "1": native2_dist.vector()["1"], "X": native2_dist.vector()["X"],
            "2": native2_dist.vector()["2"]},
        "scoring_conceding_pathways": dict(pathway2["vector"]),
        "event_player_coach_bench_runtime": dict(event2_raw),
        "stateful_tactical_mc": dict(state2["probabilities"]),
    }
    for name, vector in run2l_vectors.items():
        if set(vector) != {"1", "X", "2"} or any(
            not __import__("math").isfinite(float(v)) or float(v) < 0 for v in vector.values()
        ) or abs(sum(float(v) for v in vector.values()) - 1.0) > 1e-6:
            raise ArithmeticError(f"RUN2L {name} probability vector failed QC")

    # Verify that Run1's freeze object still hashes to its original fingerprint.
    if _canonical_payload_hash(run1_freeze_payload) != run1_freeze["freeze_sha256"]:
        raise ArithmeticError("Run1 freeze fingerprint changed before Run2-L completion")
    events.append("RUN2L_ALL_FOUR_ENGINE_VECTORS_QC_PASSED")

    checks = {
        "native_run1_vector_valid": _probability_vector_valid(run1_vectors["native_score_core"]) and native1["qc"]["pass"],
        "pathway_run1_vector_valid": _probability_vector_valid(run1_vectors["scoring_conceding_pathways"]) and pathway1["qc"]["pass"],
        "event_run1_vector_valid": _probability_vector_valid(run1_vectors["event_player_coach_bench_runtime"]),
        "stateful_run1_vector_valid": _probability_vector_valid(run1_vectors["stateful_tactical_mc"]),
        "native_run2l_vector_valid": _probability_vector_valid(run2l_vectors["native_score_core"]) and native2["qc"]["pass"],
        "pathway_run2l_vector_valid": _probability_vector_valid(run2l_vectors["scoring_conceding_pathways"]) and pathway2["qc"]["pass"],
        "event_run2l_vector_valid": _probability_vector_valid(run2l_vectors["event_player_coach_bench_runtime"]),
        "stateful_run2l_vector_valid": _probability_vector_valid(run2l_vectors["stateful_tactical_mc"]),
        "native_run2l_hard_zero_valid": native2_hz["conditional"][native1_pick] == 0.0,
        "pathway_run2l_hard_zero_valid": pathway2_hz["conditional"][pathway1["selected"]] == 0.0,
        "event_run2l_hard_zero_valid": event2_conditional[event2_removed] == 0.0,
        "stateful_run2l_hard_zero_valid": state2_hz["conditional_after_hard_zero"][state1["selected"]] == 0.0,
        "run1_freeze_integrity_valid": _canonical_payload_hash(run1_freeze_payload) == run1_freeze["freeze_sha256"],
    }
    if not all(checks.values()):
        raise ArithmeticError(f"integrated engine QC failed: {checks}")

    return {
        "status": "ALL_FOUR_ENGINES_EXECUTED_QC_PASSED",
        "execution_mode": "SEQUENTIAL_RUN1_FREEZE_THEN_RUN2L",
        "execution_order": events,
        "run1_freeze": run1_freeze,
        "engines": {
            "native_score_core": {"status": "EXECUTED", "run1": native1, "run2l": {**native2, "hard_zero": native2_hz}},
            "scoring_conceding_pathways": {"status": "EXECUTED", "run1": pathway1, "run2l": pathway2,
                                           "independence_audit": {"status": "INPUTS_SUPPLIED_SEPARATELY_NOT_ACQUISITION_PROOF"}},
            "event_player_coach_bench_runtime": {"status": "EXECUTED", "run1": event1, "run2l": event2,
                                                  "independence_audit": {"status": "INPUTS_SUPPLIED_SEPARATELY_NOT_ACQUISITION_PROOF"}},
            "stateful_tactical_mc": {"status": "EXECUTED", "run1": state1, "run2l": state2,
                                     "run2l_hard_zero": state2_hz},
        },
        "qc": {"checks": checks, "pass": True},
        "fusion_status": "NOT_PERFORMED_UNCALIBRATED_ENGINES",
        "prediction_release_status": "REQUIRES_INDEPENDENT_RUN2L_ACQUISITION_POSTMORTEM_AND_CHRONOLOGICAL_CALIBRATION",
        "execution_qualification": "SEQUENTIAL_ENGINE_EXECUTION_ONLY_INPUT_ACQUISITION_AND_POSTMORTEM_NOT_PROVEN",
        "note": "Typed Run1 and Run2-L inputs are supplied before execution; this is not proof of fresh sequential evidence acquisition, a completed postmortem, or a real-match forecast."
    }


def execute_integrated_engines(*, evidence_manifest: dict, native_run1: RunConfig, native_run2l: RunConfig,
        pathway_run1: RunConfig, pathway_run1_signals: Sequence[PathwaySignal],
        pathway_run2l: RunConfig, pathway_run2l_signals: Sequence[PathwaySignal],
        event_run1: EventModel, event_run2l: EventModel,
        stateful_run1: MatchConfig, stateful_run2l: MatchConfig,
        fusion_calibration: dict | None = None) -> dict:
    """Public fail-closed entry point: validate evidence before any engine is called."""
    evidence_qc = validate_match_evidence(evidence_manifest)
    # Validate every engine-specific payload before invoking any numerical engine.
    for label, cfg in (("native_run1", native_run1), ("native_run2l", native_run2l),
                       ("pathway_run1", pathway_run1), ("pathway_run2l", pathway_run2l)):
        if not isinstance(cfg, RunConfig):
            raise EvidenceGateError(f"{label}: expected RunConfig; raw/untyped payload blocked")
        if not all(isinstance(v, (int, float)) and __import__('math').isfinite(v) and v > 0
                   for v in (cfg.home_lambda, cfg.away_lambda)):
            raise EvidenceGateError(f"{label}: lambdas must be finite positive numeric values")
        if cfg.samples < 1 or cfg.max_goals < 1 or not (0 < cfg.tail_tolerance < 1e-6):
            raise EvidenceGateError(f"{label}: invalid samples/grid/tail settings")
    if not all(isinstance(x, PathwaySignal) for x in (*pathway_run1_signals, *pathway_run2l_signals)):
        raise EvidenceGateError("pathway signals must be typed PathwaySignal records")
    for sig in pathway_run1_signals:
        sig.validate(pathway_run1.kickoff_utc)
    for sig in pathway_run2l_signals:
        sig.validate(pathway_run2l.kickoff_utc)
    for label, model in (("event_run1", event_run1), ("event_run2l", event_run2l)):
        try: model.validate()
        except Exception as exc: raise EvidenceGateError(f"{label}: preflight validation failed: {exc}") from exc
    for label, cfg in (("stateful_run1", stateful_run1), ("stateful_run2l", stateful_run2l)):
        try: cfg.validate()
        except Exception as exc: raise EvidenceGateError(f"{label}: preflight validation failed: {exc}") from exc
    payloads = _engine_payloads(
        native_run1=native_run1, native_run2l=native_run2l,
        pathway_run1=pathway_run1, pathway_run1_signals=pathway_run1_signals,
        pathway_run2l=pathway_run2l, pathway_run2l_signals=pathway_run2l_signals,
        event_run1=event_run1, event_run2l=event_run2l,
        stateful_run1=stateful_run1, stateful_run2l=stateful_run2l)
    binding_qc = _validate_engine_input_bindings(evidence_manifest, payloads)
    _validate_engine_source_links(evidence_manifest, pathway_run1_signals,
        pathway_run2l_signals, event_run1, event_run2l, stateful_run1, stateful_run2l)
    # Fingerprint binds the exact evidence manifest accepted at the engine boundary.
    canonical = json.dumps(evidence_manifest, sort_keys=True, separators=(",", ":"), default=str)
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    out = _execute_integrated_engines_unchecked(
        native_run1=native_run1, native_run2l=native_run2l,
        pathway_run1=pathway_run1, pathway_run1_signals=pathway_run1_signals,
        pathway_run2l=pathway_run2l, pathway_run2l_signals=pathway_run2l_signals,
        event_run1=event_run1, event_run2l=event_run2l,
        stateful_run1=stateful_run1, stateful_run2l=stateful_run2l)
    out["execution_profile"] = "REAL_MATCH_EVIDENCE_GATED"
    out["evidence_qc"] = evidence_qc
    out["engine_input_binding_qc"] = binding_qc
    out["evidence_manifest_sha256"] = fingerprint
    out["prediction_release_status"] = "EVIDENCE_GATE_PASSED_BUT_CALIBRATION_AND_INPUT_BINDING_STILL_REQUIRE_VALIDATION"
    # AMD371: collect all eight run/engine vectors centrally. Never substitute
    # equal weights or synthetic calibration when the chronological artifact is absent.
    vectors = collect_eight_vectors(out)
    out["amd371_fusion_inputs"] = {
        "status": "ALL_EIGHT_ENGINE_RUN_VECTORS_COLLECTED_AND_VALIDATED",
        "vector_count": len(vectors),
        "vectors": vectors,
    }
    if fusion_calibration is None:
        out["fusion_status"] = "BLOCKED_MISSING_CHRONOLOGICAL_CALIBRATION_ARTIFACT"
        out["fusion"] = {
            "status": "NOT_RELEASED",
            "reason": "No independently validated chronological rolling-origin calibration artifact was supplied.",
        }
        out["prediction_release_status"] = "BLOCKED_MISSING_FUSION_CALIBRATION"
    else:
        try:
            out["fusion"] = fuse_eight_vectors(vectors, fusion_calibration)
            out["fusion_status"] = out["fusion"]["status"]
            out["prediction_release_status"] = "FUSED_BUT_REQUIRES_MATCH_SPECIFIC_EVIDENCE_RELEASE_GATES"
        except FusionGateError as exc:
            out["fusion_status"] = "BLOCKED_INVALID_CHRONOLOGICAL_CALIBRATION_ARTIFACT"
            out["fusion"] = {"status": "NOT_RELEASED", "reason": str(exc)}
            out["prediction_release_status"] = "BLOCKED_INVALID_FUSION_CALIBRATION"
    return out

def execute_verified_match(*, evidence_manifest: dict, **engine_inputs) -> dict:
    """Compatibility alias for the single verified public execution path."""
    return execute_integrated_engines(evidence_manifest=evidence_manifest, **engine_inputs)