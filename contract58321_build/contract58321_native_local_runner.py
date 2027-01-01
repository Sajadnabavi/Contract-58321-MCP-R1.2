"""AMD375: native, in-process execution of each Contract 58321 engine run.

This adapter removes the remote simulation-server requirement from the numerical
engine boundary. Acquisition and typed feature construction remain explicit inputs:
this module never fabricates missing evidence or silently turns UNKNOWN into zero.
Run1 and Run2-L are invoked separately by the sequential coordinator.
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from hashlib import sha256
import json
import math
from typing import Any, Mapping, Sequence

from contract58321_evidence import validate_match_evidence, EvidenceGateError
from contract58321_engine import _validate_engine_source_links
from contract58321_native import RunConfig, score_distribution, monte_carlo, validate_distribution
from contract58321_pathways import PathwaySignal, _run as run_pathway
from contract58321_runtime import EventModel, simulate_event_pathway
from contract58321_stateful import MatchConfig, run_stateful_mc

ENGINE_NAMES = (
    "native_score_core",
    "scoring_conceding_pathways",
    "event_player_coach_bench_runtime",
    "stateful_tactical_mc",
)
CLASSES = ("1", "X", "2")


class NativeRunError(ValueError):
    """Raised when a run cannot be safely executed inside this process."""


def _canonical_value(value: Any) -> Any:
    if is_dataclass(value):
        return _canonical_value(asdict(value))
    if isinstance(value, float) and not math.isfinite(value):
        return {"__nonfinite_float__": "NAN" if math.isnan(value) else ("POS_INF" if value > 0 else "NEG_INF")}
    if isinstance(value, Mapping):
        return {str(k): _canonical_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(v) for v in value]
    return value


def _digest(value: Any) -> str:
    raw = json.dumps(_canonical_value(value), sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")
    return sha256(raw).hexdigest()


def _vector(raw: Mapping[str, Any], label: str) -> dict[str, float]:
    if not isinstance(raw, Mapping) or set(raw) != set(CLASSES):
        raise NativeRunError(f"{label}: complete 1/X/2 vector required")
    result = {}
    for key in CLASSES:
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise NativeRunError(f"{label}: probability must be numeric")
        value = float(value)
        if not math.isfinite(value) or value < 0 or value > 1:
            raise NativeRunError(f"{label}: probability outside [0,1]")
        result[key] = value
    if abs(sum(result.values()) - 1.0) > 1e-8:
        raise NativeRunError(f"{label}: probabilities do not sum to one")
    return result


def _validate_native_lambda_lineage(
    manifest: Mapping[str, Any],
    native_config: RunConfig,
    lineage: Sequence[Mapping[str, Any]],
) -> dict:
    if not isinstance(lineage, (list, tuple)):
        raise NativeRunError("numeric_parameter_lineage must be a list")
    records = {str(x.get("record_id")): x for x in manifest.get("evidence_records", [])
               if isinstance(x, Mapping) and x.get("record_id")}
    sources = {str(x.get("source_id")): x for x in manifest.get("sources", [])
               if isinstance(x, Mapping) and x.get("source_id")}
    validated = {}
    for parameter, actual in (("home_lambda", native_config.home_lambda),
                              ("away_lambda", native_config.away_lambda)):
        matches = [x for x in lineage if isinstance(x, Mapping)
                   and x.get("engine") == "native_score_core"
                   and x.get("parameter") == parameter]
        if len(matches) != 1:
            raise NativeRunError(f"native_score_core:{parameter} requires exactly one lineage record")
        row = matches[0]
        value = row.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise NativeRunError(f"native_score_core:{parameter} lineage value must be finite numeric")
        if not math.isclose(float(value), float(actual), rel_tol=1e-10, abs_tol=1e-12):
            raise NativeRunError(f"native_score_core:{parameter} lineage value does not equal the consumed RunConfig input")
        if row.get("status") not in {"REAL", "VERIFIED_DERIVED", "ESTIMATED_VALID"}:
            raise NativeRunError(f"native_score_core:{parameter} UNKNOWN/unvalidated input is not consumable")
        if not str(row.get("method", "")).strip() or not str(row.get("unit", "")).strip():
            raise NativeRunError(f"native_score_core:{parameter} INPUT/METHOD/UNIT lineage is incomplete")
        record_ids = row.get("evidence_record_ids")
        source_ids = row.get("source_ids")
        if not isinstance(record_ids, list) or not record_ids or not set(record_ids).issubset(records):
            raise NativeRunError(f"native_score_core:{parameter} evidence record lineage is unresolved")
        if not isinstance(source_ids, list) or not source_ids or not set(source_ids).issubset(sources):
            raise NativeRunError(f"native_score_core:{parameter} source lineage is unresolved")
        record_source_ids = {str(records[rid].get("source_id")) for rid in record_ids}
        if not record_source_ids.issubset(set(source_ids)):
            raise NativeRunError(f"native_score_core:{parameter} evidence records and source IDs disagree")
        if row.get("status") == "ESTIMATED_VALID":
            uncertainty = row.get("uncertainty")
            sample_size = row.get("sample_size")
            if (isinstance(uncertainty, bool) or not isinstance(uncertainty, (int, float))
                    or not math.isfinite(float(uncertainty)) or float(uncertainty) < 0
                    or isinstance(sample_size, bool) or not isinstance(sample_size, int) or sample_size < 1):
                raise NativeRunError(f"native_score_core:{parameter} estimate requires sample_size and numeric uncertainty")
        validated[parameter] = {
            "value": float(value), "status": row["status"], "method": row["method"],
            "unit": row["unit"], "evidence_record_ids": sorted(record_ids),
            "source_ids": sorted(source_ids),
        }
    return validated


def execute_four_engines_for_run(
    *,
    run_label: str,
    evidence_manifest: dict,
    native_config: RunConfig,
    pathway_config: RunConfig,
    pathway_signals: Sequence[PathwaySignal],
    event_model: EventModel,
    stateful_config: MatchConfig,
    numeric_parameter_lineage: Sequence[Mapping[str, Any]],
) -> dict:
    """Execute all four numerical engines locally for exactly one independent run.

    The caller must acquire/build a fresh evidence package for each invocation.
    This function validates provenance, typed inputs and source links before
    running any engine. It returns four separate vectors; it does not invent
    fusion weights or choose a final match outcome.
    """
    if run_label not in {"RUN1", "RUN2L"}:
        raise NativeRunError("run_label must be RUN1 or RUN2L")

    try:
        evidence_qc = validate_match_evidence(evidence_manifest, run_scope=run_label)
    except EvidenceGateError as exc:
        raise NativeRunError(f"evidence gate blocked {run_label}: {exc}") from exc

    fixture = evidence_manifest["fixture"]
    kickoff = fixture["kickoff_utc"]
    if not isinstance(native_config, RunConfig) or not isinstance(pathway_config, RunConfig):
        raise NativeRunError("native and pathway inputs must be typed RunConfig instances")
    native_lineage_qc = _validate_native_lambda_lineage(evidence_manifest, native_config, numeric_parameter_lineage)
    acquisition_id = str(evidence_manifest.get("acquisition_id", "")).strip()
    if not acquisition_id or evidence_manifest.get("acquisition_run_label") != run_label:
        raise NativeRunError("evidence manifest must carry a unique acquisition_id and matching acquisition_run_label")
    if native_config.kickoff_utc != kickoff or pathway_config.kickoff_utc != kickoff:
        raise NativeRunError("engine kickoff does not match the evidence manifest")
    if not isinstance(event_model, EventModel) or event_model.kickoff_utc != kickoff:
        raise NativeRunError("event model must be typed and bound to the evidence kickoff")
    if not isinstance(stateful_config, MatchConfig):
        raise NativeRunError("stateful input must be a typed MatchConfig")
    if not (
        math.isclose(pathway_config.home_lambda, native_config.home_lambda, rel_tol=1e-10, abs_tol=1e-12)
        and math.isclose(pathway_config.away_lambda, native_config.away_lambda, rel_tol=1e-10, abs_tol=1e-12)
        and math.isclose(stateful_config.home_lambda90, native_config.home_lambda, rel_tol=1e-10, abs_tol=1e-12)
        and math.isclose(stateful_config.away_lambda90, native_config.away_lambda, rel_tol=1e-10, abs_tol=1e-12)
    ):
        raise NativeRunError("pathway and stateful base rates must match the source-lineage-validated native lambdas")
    if not isinstance(pathway_signals, (list, tuple)) or not all(
        isinstance(item, PathwaySignal) for item in pathway_signals
    ):
        raise NativeRunError("pathway signals must be typed PathwaySignal records")

    # Separate stochastic engines must not share random streams within this run.
    seeds = [native_config.seed, event_model.seed, stateful_config.seed]
    if len(set(seeds)) != len(seeds):
        raise NativeRunError("native, event and stateful engines require independent random seeds")

    try:
        event_model.validate()
        stateful_config.validate()
        for signal in pathway_signals:
            signal.validate(kickoff)
        _validate_engine_source_links(
            evidence_manifest,
            pathway_signals,
            (),
            event_model,
            # The helper expects two event models and two stateful configs.
            event_model,
            stateful_config,
            stateful_config,
        )
    except Exception as exc:
        raise NativeRunError(f"{run_label}: typed input/source-lineage validation failed: {exc}") from exc

    # Engine 1: complete-space Skellam 1/X/2 with adaptive exact-score grid.
    native_dist = score_distribution(
        native_config.home_lambda, native_config.away_lambda,
        native_config.max_goals, native_config.tail_tolerance,
    )
    native_qc = validate_distribution(native_dist)
    if not native_qc["pass"]:
        raise NativeRunError("native score-core numerical QC failed")
    native_mc = monte_carlo(native_config)

    # Engine 2: evidence-backed scoring/conceding pathway transformation.
    pathway_output = run_pathway(f"{run_label}_PATHWAYS", pathway_config, pathway_signals)

    # Engine 3: event/player/coach/bench runtime. Missing interventions remain absent;
    # their absence is not encoded as a measured zero-effect.
    event_output = simulate_event_pathway(event_model)

    # Engine 4: stateful tactical Monte Carlo with explicit score-state transitions.
    stateful_output = run_stateful_mc(stateful_config)

    vectors = {
        "native_score_core": _vector(native_dist.vector(), "native_score_core"),
        "scoring_conceding_pathways": _vector(pathway_output["vector"], "scoring_conceding_pathways"),
        "event_player_coach_bench_runtime": _vector(event_output["probabilities"], "event_player_coach_bench_runtime"),
        "stateful_tactical_mc": _vector(stateful_output["probabilities"], "stateful_tactical_mc"),
    }
    inputs = {
        "native": asdict(native_config),
        "pathway": asdict(pathway_config),
        "pathway_signals": [asdict(x) for x in pathway_signals],
        "event": asdict(event_model),
        "stateful": asdict(stateful_config),
    }
    return {
        "status": "FOUR_NATIVE_ENGINES_EXECUTED",
        "run_label": run_label,
        "acquisition_id": acquisition_id,
        "execution_mode": "IN_PROCESS_NO_RENDER_NO_REMOTE_SIMULATION_SERVER",
        "fixture": dict(fixture),
        "evidence_qc": evidence_qc,
        "native_parameter_lineage_qc": native_lineage_qc,
        "engine_names": list(ENGINE_NAMES),
        "engines": {
            "native_score_core": {
                "status": "EXECUTED", "vector": vectors["native_score_core"],
                "distribution": asdict(native_dist), "monte_carlo": native_mc, "qc": native_qc,
            },
            "scoring_conceding_pathways": {
                "status": "EXECUTED", "vector": vectors["scoring_conceding_pathways"],
                "output": pathway_output,
            },
            "event_player_coach_bench_runtime": {
                "status": "EXECUTED", "vector": vectors["event_player_coach_bench_runtime"],
                "output": event_output,
            },
            "stateful_tactical_mc": {
                "status": "EXECUTED", "vector": vectors["stateful_tactical_mc"],
                "output": stateful_output,
            },
        },
        "probability_vectors": vectors,
        "input_sha256": _digest(inputs),
        "evidence_manifest_sha256": _digest(evidence_manifest),
        "run_random_seeds": {
            "native_score_core": native_config.seed,
            "event_player_coach_bench_runtime": event_model.seed,
            "stateful_tactical_mc": stateful_config.seed,
        },
        "fusion_status": "NOT_PERFORMED_REQUIRES_EIGHT_VECTORS_AND_CHRONOLOGICAL_CALIBRATION",
        "prediction_release_status": "NOT_AUTHORIZED_BY_SINGLE_RUN_EXECUTION",
    }


def assemble_eight_vector_input(run1: Mapping[str, Any], run2l: Mapping[str, Any]) -> dict:
    """Assemble AMD371's exact eight-vector shape after two separate run calls."""
    if run1.get("run_label") != "RUN1" or run2l.get("run_label") != "RUN2L":
        raise NativeRunError("AMD371 assembly requires distinct RUN1 and RUN2L artifacts")
    if run1.get("input_sha256") == run2l.get("input_sha256"):
        raise NativeRunError("Run1 and Run2-L engine inputs are identical; independence not proven")
    if not run1.get("acquisition_id") or not run2l.get("acquisition_id") or run1["acquisition_id"] == run2l["acquisition_id"]:
        raise NativeRunError("Run1 and Run2-L require distinct acquisition IDs")
    for engine in ("native_score_core", "event_player_coach_bench_runtime", "stateful_tactical_mc"):
        if run1.get("run_random_seeds", {}).get(engine) == run2l.get("run_random_seeds", {}).get(engine):
            raise NativeRunError(f"{engine}: Run1 and Run2-L must use independent random seeds")
    if run1.get("evidence_manifest_sha256") == run2l.get("evidence_manifest_sha256"):
        raise NativeRunError("Run1 and Run2-L evidence manifests are identical; fresh acquisition not proven")
    if set(run1.get("probability_vectors", {})) != set(ENGINE_NAMES):
        raise NativeRunError("Run1 does not contain all four engine vectors")
    if set(run2l.get("probability_vectors", {})) != set(ENGINE_NAMES):
        raise NativeRunError("Run2-L does not contain all four engine vectors")
    engines = {}
    for name in ENGINE_NAMES:
        engines[name] = {
            "run1": {"vector": _vector(run1["probability_vectors"][name], f"{name}:RUN1")},
            "run2l": {"vector": _vector(run2l["probability_vectors"][name], f"{name}:RUN2L")},
        }
    return {
        "status": "AMD371_EIGHT_VECTORS_ASSEMBLED",
        "engines": engines,
        "vector_count": 8,
        "run1_input_sha256": run1["input_sha256"],
        "run2l_input_sha256": run2l["input_sha256"],
        "run1_evidence_sha256": run1["evidence_manifest_sha256"],
        "run2l_evidence_sha256": run2l["evidence_manifest_sha256"],
        "fusion_status": "BLOCKED_UNTIL_CHRONOLOGICAL_CALIBRATION_ARTIFACT_IS_VALIDATED",
    }
