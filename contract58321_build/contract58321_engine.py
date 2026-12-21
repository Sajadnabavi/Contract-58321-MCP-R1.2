"""Contract 58321 R5.41 in-environment execution orchestrator.

Calls each registered numerical engine with caller-supplied, provenance-validated
inputs. It deliberately does not blend uncalibrated engines or invent missing data.
"""
from __future__ import annotations
from dataclasses import asdict
from typing import Sequence
import hashlib, json
from contract58321_evidence import validate_match_evidence, EvidenceGateError
from contract58321_lineage import collect_engine_parameters, validate_engine_parameter_lineage

from contract58321_native import RunConfig, execute_pair as execute_native_pair
from contract58321_pathways import PathwaySignal, execute_pathway_pair
from contract58321_runtime import EventModel, execute_event_run2l, select_run1_class
from contract58321_stateful import MatchConfig, run_stateful_mc, run2l_three_class_then_hard_zero


def _execute_integrated_engines_unchecked(*, native_run1: RunConfig, native_run2l: RunConfig,
        pathway_run1: RunConfig, pathway_run1_signals: Sequence[PathwaySignal],
        pathway_run2l: RunConfig, pathway_run2l_signals: Sequence[PathwaySignal],
        event_run1: EventModel, event_run2l: EventModel,
        stateful_run1: MatchConfig, stateful_run2l: MatchConfig) -> dict:
    """Execute all four engines and return separate, auditable outputs.

    Pathway/native are analytical score-rate branches; event runtime and stateful
    MC are scenario branches. No cross-engine averaging is performed because
    these engines are not yet jointly calibrated on a common chronological holdout.
    """
    native = execute_native_pair(native_run1, native_run2l)
    pathway = execute_pathway_pair(pathway_run1, pathway_run1_signals,
                                   pathway_run2l, pathway_run2l_signals)
    event = execute_event_run2l(event_run1, event_run2l)
    state1 = run_stateful_mc(stateful_run1)
    state2 = run_stateful_mc(stateful_run2l)
    state1_selected = select_run1_class(state1['probabilities'])
    state1 = {**state1, 'selected': state1_selected}
    stateful_run2l_after_zero = run2l_three_class_then_hard_zero(
        state2['probabilities'], state1_selected)

    checks = {
        'native_run1_vector_valid': abs(sum(native['run1']['distribution'][k] for k in ('p1','px','p2')) - 1) <= 1e-10,
        'pathway_run1_vector_valid': abs(sum(pathway['run1']['vector'].values()) - 1) <= 1e-10,
        'event_run1_vector_valid': abs(sum(event['run1']['probabilities'].values()) - 1) <= 1e-10,
        'stateful_run1_vector_valid': abs(sum(state1['probabilities'].values()) - 1) <= 1e-10,
        'stateful_run2l_vector_valid': abs(sum(state2['probabilities'].values()) - 1) <= 1e-10,
        'pathway_run2l_hard_zero_valid': pathway['run2l']['hard_zero']['conditional'][pathway['run1']['selected']] == 0.0,
        'event_run2l_hard_zero_valid': event['run2l']['conditional_after_hard_zero'][event['run1']['selected']] == 0.0,
        'stateful_run2l_hard_zero_valid': stateful_run2l_after_zero['conditional_after_hard_zero'][state1_selected] == 0.0,
    }
    if not all(checks.values()):
        raise ArithmeticError(f'integrated engine QC failed: {checks}')
    return {
        'status': 'ALL_FOUR_ENGINES_EXECUTED_QC_PASSED',
        'engines': {
            'native_score_core': {'status':'EXECUTED','run1':native['run1'],'run2l':native['run2l']},
            'scoring_conceding_pathways': {'status':'EXECUTED','run1':pathway['run1'],'run2l':pathway['run2l'],'independence_audit':pathway.get('independence_audit')},
            'event_player_coach_bench_runtime': {'status':'EXECUTED','run1':event['run1'],'run2l':event['run2l'],'independence_audit':event['independence_audit']},
            'stateful_tactical_mc': {'status':'EXECUTED','run1':state1,'run2l':state2,'run2l_hard_zero':stateful_run2l_after_zero},
        },
        'qc': {'checks':checks,'pass':True},
        'fusion_status':'NOT_PERFORMED_UNCALIBRATED_ENGINES',
        'prediction_release_status':'REQUIRES_REAL_MATCH_EVIDENCE_AND_CHRONOLOGICAL_CALIBRATION',
        'note':'Synthetic smoke-test inputs demonstrate code execution only; they are not match evidence or a forecast.'
    }


def execute_integrated_engines(*, evidence_manifest: dict, native_run1: RunConfig, native_run2l: RunConfig,
        pathway_run1: RunConfig, pathway_run1_signals: Sequence[PathwaySignal],
        pathway_run2l: RunConfig, pathway_run2l_signals: Sequence[PathwaySignal],
        event_run1: EventModel, event_run2l: EventModel,
        stateful_run1: MatchConfig, stateful_run2l: MatchConfig) -> dict:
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
    # Bind every match-driving numeric value to a typed evidence record before execution.
    engine_parameters = collect_engine_parameters(
        native_run1=native_run1, native_run2l=native_run2l,
        pathway_run1=pathway_run1, pathway_run1_signals=pathway_run1_signals,
        pathway_run2l=pathway_run2l, pathway_run2l_signals=pathway_run2l_signals,
        event_run1=event_run1, event_run2l=event_run2l,
        stateful_run1=stateful_run1, stateful_run2l=stateful_run2l)
    parameter_lineage_qc = validate_engine_parameter_lineage(evidence_manifest, engine_parameters)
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
    out["evidence_manifest_sha256"] = fingerprint
    out["parameter_lineage_qc"] = parameter_lineage_qc
    out["prediction_release_status"] = (
        "EVIDENCE_AND_PARAMETER_LINEAGE_PASSED_BUT_RUN2L_INDEPENDENCE_OR_CALIBRATION_REMAINS_UNVERIFIED"
        if parameter_lineage_qc["run1_run2l_independence"] != "NO_SHARED_RECORD_OR_DEPENDENCY_OVERLAP_DETECTED"
        else "EVIDENCE_AND_PARAMETER_LINEAGE_PASSED_BUT_CHRONOLOGICAL_CALIBRATION_REMAINS_UNVERIFIED")
    return out

def execute_verified_match(*, evidence_manifest: dict, **engine_inputs) -> dict:
    """Compatibility alias for the single verified public execution path."""
    return execute_integrated_engines(evidence_manifest=evidence_manifest, **engine_inputs)