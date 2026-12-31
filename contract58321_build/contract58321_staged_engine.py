"""AMD331 staged single-run numerical execution.

This module executes exactly one independently acquired run at a time. It does
not perform evidence acquisition, authenticate provider truth, or release a
forecast. The caller must supply typed inputs whose hashes and source lineage
are bound to the server-validated single-run evidence manifest.
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from hashlib import sha256
import json
import math
from typing import Any, Mapping, Sequence
from datetime import datetime, timedelta, timezone

from contract58321_native import RunConfig, score_distribution, select_run1, validate_distribution
from contract58321_pathways import PathwaySignal, _run as execute_pathway_run
from contract58321_runtime import EventModel, simulate_event_pathway
from contract58321_stateful import MatchConfig, run_stateful_mc

ENGINE_NAMES = (
    "native_score_core",
    "scoring_conceding_pathways",
    "event_player_coach_bench_runtime",
    "stateful_tactical_mc",
)


class StagedExecutionBlocked(ValueError):
    pass


def _plain(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, tuple):
        return [_plain(x) for x in value]
    if isinstance(value, list):
        return [_plain(x) for x in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def canonical_sha256(value: Any) -> str:
    raw = json.dumps(_plain(value), sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")
    return sha256(raw).hexdigest()


def _validate_manifest(manifest: Mapping[str, Any], run_label: str) -> dict:
    if not isinstance(manifest, Mapping) or manifest.get("mode") != "REAL_MATCH":
        raise StagedExecutionBlocked("single-run evidence manifest must declare REAL_MATCH")
    if manifest.get("run_label") != run_label:
        raise StagedExecutionBlocked("evidence manifest run_label mismatch")
    fixture = manifest.get("fixture")
    if not isinstance(fixture, Mapping) or not all(
        str(fixture.get(k, "")).strip() for k in ("home", "away", "competition", "venue", "kickoff_utc")
    ):
        raise StagedExecutionBlocked("fixture identity, venue and kickoff are mandatory")
    acquisition = manifest.get("acquisition")
    if not isinstance(acquisition, Mapping) or not acquisition.get("acquisition_id"):
        raise StagedExecutionBlocked("server acquisition_id is mandatory")
    if acquisition.get("run_label") != run_label:
        raise StagedExecutionBlocked("acquisition run_label does not match staged execution")
    records = manifest.get("evidence_records")
    if not isinstance(records, list) or not records:
        raise StagedExecutionBlocked("single-run evidence_records are required")
    expected_windows = ({"run1_home_all_venue", "run1_away_all_venue"} if run_label == "RUN1"
                        else {"run2l_home_home", "run2l_away_away"})
    counts = acquisition.get("sample_counts")
    windows = acquisition.get("windows")
    if acquisition.get("sample_target_met") is not True:
        raise StagedExecutionBlocked("both independently acquired five-match windows must meet target")
    if not isinstance(counts, Mapping) or set(counts) != expected_windows:
        raise StagedExecutionBlocked("single-run sample counts must match exactly the two requested windows")
    if not isinstance(windows, Mapping) or set(windows) != expected_windows:
        raise StagedExecutionBlocked("single-run acquisition must contain exactly the two requested windows")
    kickoff = datetime.fromisoformat(str(fixture["kickoff_utc"]).replace("Z", "+00:00"))
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise StagedExecutionBlocked("fixture kickoff must be timezone-aware")
    cutoff = kickoff.astimezone(timezone.utc) - timedelta(minutes=10)
    for window_name in expected_windows:
        window = windows[window_name]
        matches = window.get("matches") if isinstance(window, Mapping) else None
        if (not isinstance(matches, list) or len(matches) < 5
                or counts[window_name] != len(matches)
                or window.get("sample_count") != len(matches)
                or window.get("sample_target_met") is not True):
            raise StagedExecutionBlocked(f"{window_name} must contain at least five acquired match records")
        ids = []
        for match in matches:
            if not isinstance(match, Mapping):
                raise StagedExecutionBlocked(f"{window_name} contains a malformed match record")
            match_id = str(match.get("match_id", "")).strip()
            if not match_id or match_id in ids:
                raise StagedExecutionBlocked(f"{window_name} match IDs must be unique and non-empty")
            ids.append(match_id)
            match_time = match.get("match_utc")
            try:
                dt = datetime.fromisoformat(str(match_time).replace("Z", "+00:00"))
            except ValueError as exc:
                raise StagedExecutionBlocked(f"{window_name} match_utc must be ISO-8601") from exc
            if dt.tzinfo is None or dt.utcoffset() is None or dt.astimezone(timezone.utc) >= cutoff:
                raise StagedExecutionBlocked(f"{window_name} contains a match at/after the T-10 evidence cutoff")
        if run_label == "RUN2L":
            expected_venue = "home" if window_name == "run2l_home_home" else "away"
            if any(match.get("venue") != expected_venue for match in matches):
                raise StagedExecutionBlocked(f"{window_name} contains a match from the wrong venue split")
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        raise StagedExecutionBlocked("source ledger is required")
    source_ids = {row.get("source_id") for row in sources if isinstance(row, Mapping)}
    if not source_ids or None in source_ids:
        raise StagedExecutionBlocked("source ledger contains invalid IDs")
    record_ids = set()
    for row in records:
        if not isinstance(row, Mapping):
            raise StagedExecutionBlocked("evidence record must be an object")
        rid = row.get("record_id")
        if not isinstance(rid, str) or not rid or rid in record_ids:
            raise StagedExecutionBlocked("evidence record IDs must be unique non-empty strings")
        record_ids.add(rid)
        if row.get("source_id") not in source_ids:
            raise StagedExecutionBlocked(f"evidence record {rid} has no source-ledger binding")
        if row.get("status") not in {"REAL", "VERIFIED_DERIVED", "ESTIMATED_VALID"}:
            raise StagedExecutionBlocked(f"evidence record {rid} is not eligible for execution")
        if row.get("value") is None:
            raise StagedExecutionBlocked(f"evidence record {rid} has no numeric or structured value")
    bindings = manifest.get("engine_input_bindings")
    consumers = manifest.get("engine_consumers")
    return {"fixture": dict(fixture), "sources": sources, "source_ids": source_ids,
            "record_ids": record_ids, "records": records, "acquisition": dict(acquisition),
            "engine_input_bindings": bindings, "engine_consumers": consumers}


def _validate_inputs(manifest: dict, run_label: str, native: RunConfig,
                     pathway: RunConfig, signals: Sequence[PathwaySignal],
                     event: EventModel, stateful: MatchConfig) -> dict:
    if not isinstance(native, RunConfig) or not isinstance(pathway, RunConfig):
        raise StagedExecutionBlocked("native and pathway configs must be typed RunConfig")
    if not isinstance(event, EventModel) or not isinstance(stateful, MatchConfig):
        raise StagedExecutionBlocked("event and stateful configs must be typed model records")
    if native.kickoff_utc != manifest["fixture"]["kickoff_utc"] or pathway.kickoff_utc != manifest["fixture"]["kickoff_utc"]:
        raise StagedExecutionBlocked("engine kickoff does not match the evidence manifest")
    for label, cfg in (("native", native), ("pathway", pathway)):
        if any(not math.isfinite(x) or x <= 0 for x in (cfg.home_lambda, cfg.away_lambda)):
            raise StagedExecutionBlocked(f"{label} rates must be finite and positive")
        if cfg.samples < 1 or cfg.max_goals < 1 or not (0 < cfg.tail_tolerance < 1e-6):
            raise StagedExecutionBlocked(f"{label} sampling/grid/tail settings are invalid")
    if not all(isinstance(s, PathwaySignal) for s in signals):
        raise StagedExecutionBlocked("all pathway signals must be typed PathwaySignal values")
    for signal in signals:
        signal.validate(pathway.kickoff_utc)
        if signal.source_id not in manifest["source_ids"]:
            raise StagedExecutionBlocked(f"pathway signal source {signal.source_id} is absent from source ledger")
    event.validate()
    stateful.validate()
    for profile in (event.home, event.away):
        for value in (profile.access_per90, profile.chance_quality,
                      profile.conversion_multiplier, profile.prevention):
            if value.source_id not in manifest["source_ids"]:
                raise StagedExecutionBlocked(f"event input source {value.source_id} is absent from source ledger")
    for intervention in event.interventions:
        if intervention.source_id not in manifest["source_ids"]:
            raise StagedExecutionBlocked(f"event intervention source {intervention.source_id} is absent from source ledger")
    for item in (*stateful.effects, *stateful.interventions):
        if item.source_id not in manifest["source_ids"]:
            raise StagedExecutionBlocked(f"stateful input source {item.source_id} is absent from source ledger")

    payloads = {
        "native_score_core": native,
        "scoring_conceding_pathways": {"config": pathway, "signals": list(signals)},
        "event_player_coach_bench_runtime": event,
        "stateful_tactical_mc": stateful,
    }
    bindings = manifest.get("engine_input_bindings")
    consumers = manifest.get("engine_consumers")
    if not isinstance(bindings, dict) or set(bindings) != set(ENGINE_NAMES):
        actual = sorted(bindings) if isinstance(bindings, dict) else type(bindings).__name__
        raise StagedExecutionBlocked(f"single-run engine_input_bindings must contain all four engines; got {actual}")
    if not isinstance(consumers, dict) or set(consumers) != set(ENGINE_NAMES):
        actual = sorted(consumers) if isinstance(consumers, dict) else type(consumers).__name__
        raise StagedExecutionBlocked(f"single-run engine_consumers must contain all four engines; got {actual}")
    checked = {}
    for name in ENGINE_NAMES:
        binding = bindings[name]
        if not isinstance(binding, Mapping) or set(binding) != {"payload_sha256", "evidence_record_ids"}:
            raise StagedExecutionBlocked(f"{name} binding schema is invalid")
        digest = canonical_sha256(payloads[name])
        if binding.get("payload_sha256") != digest:
            raise StagedExecutionBlocked(f"{name} payload hash does not match the evidence manifest")
        ids = binding.get("evidence_record_ids")
        allowed = consumers[name]
        if not isinstance(ids, list) or not ids or not isinstance(allowed, list) or not set(ids).issubset(set(allowed)):
            raise StagedExecutionBlocked(f"{name} evidence consumer binding is invalid")
        if not set(ids).issubset(manifest["record_ids"]):
            raise StagedExecutionBlocked(f"{name} binding references unknown evidence records")
        checked[name] = {"payload_sha256": digest, "evidence_record_ids": list(ids)}
    return {"status": "ALL_FOUR_SINGLE_RUN_INPUTS_BOUND", "engines": checked}


def _conditional_run2l(vector: Mapping[str, float], run1_selected_class: str) -> dict:
    if run1_selected_class not in {"1", "X", "2"}:
        raise StagedExecutionBlocked("RUN2L requires the server-stored Run1 selected class")
    if set(vector) != {"1", "X", "2"}:
        raise StagedExecutionBlocked("RUN2L engine output must contain a complete 1/X/2 vector")
    removed = {"1", run1_selected_class}
    survivors = [c for c in ("1", "X", "2") if c not in removed]
    denominator = sum(float(vector[c]) for c in survivors)
    if not math.isfinite(denominator) or denominator <= 0:
        raise StagedExecutionBlocked("RUN2L surviving probability mass is zero")
    conditional = {c: (float(vector[c]) / denominator if c in survivors else 0.0)
                   for c in ("1", "X", "2")}
    return {"pre_exclusion": dict(vector), "excluded_classes": sorted(removed),
            "denominator": denominator, "conditional": conditional,
            "selected": max(survivors, key=lambda c: (conditional[c], c == "X"))}


def execute_single_run(*, run_label: str, evidence_manifest: Mapping[str, Any],
                       native_config: RunConfig, pathway_config: RunConfig,
                       pathway_signals: Sequence[PathwaySignal],
                       event_model: EventModel, stateful_config: MatchConfig,
                       run1_selected_class: str | None = None) -> dict:
    """Execute all four engines for one run only; never acquires the other run."""
    if run_label not in {"RUN1", "RUN2L"}:
        raise StagedExecutionBlocked("run_label must be RUN1 or RUN2L")
    if run_label == "RUN1" and run1_selected_class is not None:
        raise StagedExecutionBlocked("RUN1 cannot consume a prior Run1 selection")
    if run_label == "RUN2L" and run1_selected_class not in {"1", "X", "2"}:
        raise StagedExecutionBlocked("RUN2L requires a server-authenticated Run1 selection")
    manifest = _validate_manifest(evidence_manifest, run_label)
    binding_qc = _validate_inputs(manifest, run_label, native_config, pathway_config,
                                  pathway_signals, event_model, stateful_config)

    native_dist = score_distribution(native_config.home_lambda, native_config.away_lambda,
                                     native_config.max_goals, native_config.tail_tolerance)
    native_vector = native_dist.vector()
    pathway = execute_pathway_run(run_label, pathway_config, pathway_signals)
    event = simulate_event_pathway(event_model)
    stateful = run_stateful_mc(stateful_config)
    vectors = {
        "native_score_core": native_vector,
        "scoring_conceding_pathways": pathway["vector"],
        "event_player_coach_bench_runtime": event["probabilities"],
        "stateful_tactical_mc": stateful["probabilities"],
    }
    for engine, vector in vectors.items():
        if set(vector) != {"1", "X", "2"} or any(
            not math.isfinite(float(vector[k])) or float(vector[k]) < 0 for k in ("1", "X", "2")
        ) or abs(sum(float(vector[k]) for k in ("1", "X", "2")) - 1.0) > 1e-8:
            raise ArithmeticError(f"{engine} returned an invalid full-space 1X2 vector")
    selected = select_run1(native_dist) if run_label == "RUN1" else None
    if run_label == "RUN2L":
        run2l_choices = {name: _conditional_run2l(vector, run1_selected_class)
                         for name, vector in vectors.items()}
    else:
        run2l_choices = None
    return {
        "status": "FOUR_ENGINES_SINGLE_RUN_EXECUTED",
        "run_label": run_label,
        "acquisition_id": manifest["acquisition"]["acquisition_id"],
        "evidence_manifest_sha256": canonical_sha256(evidence_manifest),
        "engine_input_binding_qc": binding_qc,
        "engine_probability_outputs": vectors,
        "engine_outputs": {
            "native_score_core": {"status": "EXECUTED", "distribution": native_dist.grid,
                                  "tail_mass": native_dist.tail_mass,
                                  "qc": validate_distribution(native_dist)},
            "scoring_conceding_pathways": pathway,
            "event_player_coach_bench_runtime": event,
            "stateful_tactical_mc": stateful,
        },
        "run1_selected_class": selected,
        "run2l_conditional_choices": run2l_choices,
        "prediction_release": "BLOCKED_UNTIL_BOTH_RUNS_FUSED_CALIBRATED_AND_ALL_RELEASE_GATES_PASS",
    }
