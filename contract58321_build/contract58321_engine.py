"""Contract 58321 R5.41 in-environment execution orchestrator.

Calls each registered numerical engine with caller-supplied, provenance-validated
inputs. It deliberately does not blend uncalibrated engines or invent missing data.
"""
from __future__ import annotations
from dataclasses import asdict
from typing import Sequence
import hashlib, json
from contract58321_evidence import validate_match_evidence, EvidenceGateError

from contract58321_native import RunConfig, execute_pair as execute_native_pair
from contract58321_pathways import PathwaySignal, execute_pathway_pair
from contract58321_runtime import EventModel, execute_event_run2l, select_run1_class
from contract58321_stateful import MatchConfig, run_stateful_mc, run2l_three_class_then_hard_zero
from contract58321_goalkeeper import (
    GoalkeeperRun, GoalkeeperEvidenceError, validate_independent_runs,
    apply_goalkeeper_to_goal_rates, apply_goalkeeper_to_event_model,
    apply_goalkeeper_to_stateful, goalkeeper_audit,
)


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
                     event_run1, event_run2l, stateful_run1, stateful_run2l,
                     goalkeeper_run1=None, goalkeeper_run2l=None) -> dict:
    payloads = {
        "native_score_core": {"run1": native_run1, "run2l": native_run2l},
        "scoring_conceding_pathways": {
            "run1": {"config": pathway_run1, "signals": list(pathway_run1_signals)},
            "run2l": {"config": pathway_run2l, "signals": list(pathway_run2l_signals)},
        },
        "event_player_coach_bench_runtime": {"run1": event_run1, "run2l": event_run2l},
        "stateful_tactical_mc": {"run1": stateful_run1, "run2l": stateful_run2l},
    }
    if goalkeeper_run1 is not None or goalkeeper_run2l is not None:
        payloads["native_score_core"]["run1"] = {"config": native_run1, "goalkeeper": goalkeeper_run1}
        payloads["native_score_core"]["run2l"] = {"config": native_run2l, "goalkeeper": goalkeeper_run2l}
        payloads["scoring_conceding_pathways"]["run1"]["goalkeeper"] = goalkeeper_run1
        payloads["scoring_conceding_pathways"]["run2l"]["goalkeeper"] = goalkeeper_run2l
        payloads["event_player_coach_bench_runtime"]["run1"] = {"model": event_run1, "goalkeeper": goalkeeper_run1}
        payloads["event_player_coach_bench_runtime"]["run2l"] = {"model": event_run2l, "goalkeeper": goalkeeper_run2l}
        payloads["stateful_tactical_mc"]["run1"] = {"config": stateful_run1, "goalkeeper": goalkeeper_run1}
        payloads["stateful_tactical_mc"]["run2l"] = {"config": stateful_run2l, "goalkeeper": goalkeeper_run2l}
    return payloads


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


def _execute_integrated_engines_unchecked(*, native_run1: RunConfig, native_run2l: RunConfig,
        pathway_run1: RunConfig, pathway_run1_signals: Sequence[PathwaySignal],
        pathway_run2l: RunConfig, pathway_run2l_signals: Sequence[PathwaySignal],
        event_run1: EventModel, event_run2l: EventModel,
        stateful_run1: MatchConfig, stateful_run2l: MatchConfig,
        goalkeeper_run1: GoalkeeperRun | None = None,
        goalkeeper_run2l: GoalkeeperRun | None = None) -> dict:
    """Execute all four engines and return separate, auditable outputs.

    Pathway/native are analytical score-rate branches; event runtime and stateful
    MC are scenario branches. No cross-engine averaging is performed because
    these engines are not yet jointly calibrated on a common chronological holdout.
    """
    goalkeeper = None
    if goalkeeper_run1 is not None or goalkeeper_run2l is not None:
        if goalkeeper_run1 is None or goalkeeper_run2l is None:
            raise EvidenceGateError("both independent goalkeeper_run1 and goalkeeper_run2l are required")
        try:
            goalkeeper = goalkeeper_audit(goalkeeper_run1, goalkeeper_run2l)
            native_run1 = apply_goalkeeper_to_goal_rates(native_run1, goalkeeper_run1)
            native_run2l = apply_goalkeeper_to_goal_rates(native_run2l, goalkeeper_run2l)
            pathway_run1 = apply_goalkeeper_to_goal_rates(pathway_run1, goalkeeper_run1)
            pathway_run2l = apply_goalkeeper_to_goal_rates(pathway_run2l, goalkeeper_run2l)
            event_run1 = apply_goalkeeper_to_event_model(event_run1, goalkeeper_run1)
            event_run2l = apply_goalkeeper_to_event_model(event_run2l, goalkeeper_run2l)
            stateful_run1 = apply_goalkeeper_to_stateful(stateful_run1, goalkeeper_run1)
            stateful_run2l = apply_goalkeeper_to_stateful(stateful_run2l, goalkeeper_run2l)
        except GoalkeeperEvidenceError as exc:
            raise EvidenceGateError(f"goalkeeper preflight failed: {exc}") from exc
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
        'goalkeeper_layer': goalkeeper or {'status':'UNKNOWN_NOT_SUPPLIED','numeric_effect_applied':False},
        'note':'Synthetic smoke-test inputs demonstrate code execution only; they are not match evidence or a forecast.'
    }


def execute_integrated_engines(*, evidence_manifest: dict, native_run1: RunConfig, native_run2l: RunConfig,
        pathway_run1: RunConfig, pathway_run1_signals: Sequence[PathwaySignal],
        pathway_run2l: RunConfig, pathway_run2l_signals: Sequence[PathwaySignal],
        event_run1: EventModel, event_run2l: EventModel,
        stateful_run1: MatchConfig, stateful_run2l: MatchConfig,
        goalkeeper_run1: GoalkeeperRun | None = None,
        goalkeeper_run2l: GoalkeeperRun | None = None) -> dict:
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
    if goalkeeper_run1 is not None or goalkeeper_run2l is not None:
        if goalkeeper_run1 is None or goalkeeper_run2l is None:
            raise EvidenceGateError("both independent goalkeeper_run1 and goalkeeper_run2l are required")
        try:
            validate_independent_runs(goalkeeper_run1, goalkeeper_run2l)
        except GoalkeeperEvidenceError as exc:
            raise EvidenceGateError(f"goalkeeper independence/preflight failed: {exc}") from exc
        record_map = {str(x.get("record_id")): x for x in evidence_manifest.get("evidence_records", [])
                      if isinstance(x, dict) and x.get("record_id")}
        source_map = {str(x.get("source_id")): x for x in evidence_manifest.get("sources", [])
                      if isinstance(x, dict) and x.get("source_id")}
        for run in (goalkeeper_run1, goalkeeper_run2l):
            for profile in (run.home, run.away):
                if profile is None:
                    continue
                source = source_map.get(profile.source_id)
                if not source or source.get("url") != profile.source_url:
                    raise EvidenceGateError(f"goalkeeper source {profile.source_id} is absent from the source ledger")
                for record_id in profile.evidence_record_ids:
                    record = record_map.get(record_id)
                    if not record or record.get("source_id") != profile.source_id:
                        raise EvidenceGateError(f"goalkeeper evidence record {record_id} is absent or has mismatched source")
        binding = evidence_manifest.get("goalkeeper_input_bindings")
        expected = {
            "run1_sha256": goalkeeper_run1.fingerprint(),
            "run2l_sha256": goalkeeper_run2l.fingerprint(),
        }
        if not isinstance(binding, dict) or binding != expected:
            raise EvidenceGateError("goalkeeper_input_bindings must match the independent Run1 and Run2-L fingerprints")
    payloads = _engine_payloads(
        native_run1=native_run1, native_run2l=native_run2l,
        pathway_run1=pathway_run1, pathway_run1_signals=pathway_run1_signals,
        pathway_run2l=pathway_run2l, pathway_run2l_signals=pathway_run2l_signals,
        event_run1=event_run1, event_run2l=event_run2l,
        stateful_run1=stateful_run1, stateful_run2l=stateful_run2l,
        goalkeeper_run1=goalkeeper_run1, goalkeeper_run2l=goalkeeper_run2l)
    binding_qc = _validate_engine_input_bindings(evidence_manifest, payloads)
    if goalkeeper_run1 is not None and goalkeeper_run2l is not None:
        keeper_ids = {
            "run1": {rid for profile in (goalkeeper_run1.home, goalkeeper_run1.away)
                     if profile for rid in profile.evidence_record_ids},
            "run2l": {rid for profile in (goalkeeper_run2l.home, goalkeeper_run2l.away)
                      if profile for rid in profile.evidence_record_ids},
        }
        for engine_name in ENGINE_NAMES:
            engine_binding = evidence_manifest["engine_input_bindings"][engine_name]
            for run_name, run_key in (("run1", "run1_evidence_record_ids"),
                                      ("run2l", "run2l_evidence_record_ids")):
                if not keeper_ids[run_name].issubset(set(engine_binding[run_key])):
                    raise EvidenceGateError(
                        f"{engine_name}:{run_name}: goalkeeper evidence IDs must be explicitly assigned to this numerical consumer")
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
        stateful_run1=stateful_run1, stateful_run2l=stateful_run2l,
        goalkeeper_run1=goalkeeper_run1, goalkeeper_run2l=goalkeeper_run2l)
    out["execution_profile"] = "REAL_MATCH_EVIDENCE_GATED"
    out["evidence_qc"] = evidence_qc
    out["engine_input_binding_qc"] = binding_qc
    out["evidence_manifest_sha256"] = fingerprint
    out["prediction_release_status"] = "EVIDENCE_GATE_PASSED_BUT_CALIBRATION_AND_INPUT_BINDING_STILL_REQUIRE_VALIDATION"
    return out

def execute_verified_match(*, evidence_manifest: dict, **engine_inputs) -> dict:
    """Compatibility alias for the single verified public execution path."""
    return execute_integrated_engines(evidence_manifest=evidence_manifest, **engine_inputs)