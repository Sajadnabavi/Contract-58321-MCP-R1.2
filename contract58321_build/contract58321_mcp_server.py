"""Contract 58321 stateless MCP/HTTP bridge.

This server exposes the existing four numerical engines through MCP Streamable
HTTP JSON-RPC and a health endpoint. It is not a data provider: REAL_MATCH
execution is fail-closed and requires complete provenance-bearing inputs.
"""
from __future__ import annotations
import os, json, traceback, hashlib, hmac
from datetime import datetime, timezone
from dataclasses import fields, asdict, is_dataclass
from typing import Any
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, HTMLResponse, Response

from contract58321_engine import execute_integrated_engines, _current_engine_source_sha256
from contract58321_fusion import fuse_run1_decision, FusionBlocked
from contract58321_evidence import EvidenceGateError
from contract58321_native import RunConfig
from contract58321_pathways import PathwaySignal
from contract58321_runtime import EvidenceValue, TeamPathway, TacticalIntervention, EventModel
from contract58321_stateful import Effect, Intervention, MatchConfig
from contract58321_football_data_adapter import acquire_run2l_samples, ProviderError
from contract58321_openligadb import fetch_league_matches, OpenLigaDBError
from contract58321_free_feature_builder import build_openligadb_features
from contract58321_multi_provider import acquire_multi_provider_match_evidence
from contract58321_evidence_acquisition import acquire_professional_evidence
from contract58321_mcp_lifecycle import acquire_one_run
from contract58321_evidence_acquisition import acquire_professional_evidence_run
from contract58321_lifecycle_store import (
    commit_stage as lifecycle_commit_stage,
    load_state as lifecycle_load_state,
    LifecycleStoreError,
)
from contract58321_staged_engine import execute_single_run, canonical_sha256 as _lifecycle_canonical_hash
from contract58321_fixture_discovery import discover_fixture_by_names
from contract58321_independent_history import acquire_independent_recent_windows
from contract58321_history_reconstruction import reconstruct_history_from_open_matchday
from contract58321_open_matchday import acquire_open_matchday_features
from contract58321_open_matchday_registry import resolve_open_matchday_folder
from contract58321_amd257_pipeline import run_pipeline as run_amd257_prediction, run_pipeline_by_names as run_amd257_prediction_by_names
from contract58321_run2l_behavior import build_run2l_behavior_features
from contract58321_tactical_features import build_tactical_features
from contract58321_draw_state_bridge import build_dual_run_draw_configs
from contract58321_chatgpt_evidence import (
    validate_independent_pair, validate_package_engine_bindings, AnalystPackageError
)

from contract58321_xg_training import build_xg_training_rows, train_xg_both
from contract58321_amd305_historical_xg import collect_historical_xg_windows
from contract58321_amd303_runtime import predict_xg_rates
from contract58321_draw_calibration import train_draw_both
from contract58321_forecast_archive import (
    write_forecast as archive_write_forecast,
    settle_forecast as archive_settle_forecast,
    durability_probe as archive_durability_probe,
)

APP_VERSION = "58321-MCP-0.4.6"
MAX_MCP_BODY_BYTES = 2 * 1024 * 1024
app = FastAPI(title="Contract 58321 MCP Bridge", version=APP_VERSION)


def _authorize_mcp(request: Request):
    """Require a deployment secret; never expose an unauthenticated execution API."""
    expected = os.getenv("CONTRACT58321_MCP_BEARER_TOKEN", "")
    if len(expected) < 32:
        return JSONResponse({"error": "MCP authentication is not configured; service is fail-closed"}, status_code=503)
    supplied = request.headers.get("authorization", "")
    prefix = "Bearer "
    if not supplied.startswith(prefix) or not hmac.compare_digest(supplied[len(prefix):], expected):
        return JSONResponse({"error": "Unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_MCP_BODY_BYTES:
                return JSONResponse({"error": "Request body too large"}, status_code=413)
        except ValueError:
            return JSONResponse({"error": "Invalid Content-Length"}, status_code=400)
    return None


def _only_fields(cls, data):
    if not isinstance(data, dict):
        raise ValueError(f"{cls.__name__} must be a JSON object")
    allowed = {f.name for f in fields(cls)}
    extra = set(data) - allowed
    if extra:
        raise ValueError(f"{cls.__name__}: unknown fields {sorted(extra)}")
    return cls(**data)


def _evidence_value(x): return _only_fields(EvidenceValue, x)
def _team_pathway(x):
    d=dict(x); d["access_per90"]=_evidence_value(d["access_per90"]); d["chance_quality"]=_evidence_value(d["chance_quality"])
    d["conversion_multiplier"]=_evidence_value(d["conversion_multiplier"]); d["prevention"]=_evidence_value(d["prevention"])
    return _only_fields(TeamPathway,d)
def _tactical_intervention(x): return _only_fields(TacticalIntervention,x)
def _event_model(x):
    d=dict(x); d["home"]=_team_pathway(d["home"]); d["away"]=_team_pathway(d["away"])
    d["interventions"]=tuple(_tactical_intervention(v) for v in d.get("interventions",[]))
    return _only_fields(EventModel,d)
def _match_config(x):
    d=dict(x); d["effects"]=tuple(_only_fields(Effect,v) for v in d.get("effects",[]))
    d["interventions"]=tuple(_only_fields(Intervention,v) for v in d.get("interventions",[]))
    return _only_fields(MatchConfig,d)
def _run_config(x): return _only_fields(RunConfig,x)
def _pathway_signal(x): return _only_fields(PathwaySignal,x)


def _canonical_hash(obj):
    if is_dataclass(obj): obj=asdict(obj)
    raw=json.dumps(obj,sort_keys=True,separators=(",",":"),default=str,allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_input_bindings(manifest, payloads):
    """Bind every numeric engine payload to evidence IDs and immutable hashes."""
    bindings=manifest.get("engine_input_bindings")
    consumers=manifest.get("engine_consumers") or {}
    required=("native_score_core","scoring_conceding_pathways","event_player_coach_bench_runtime","stateful_tactical_mc")
    if not isinstance(bindings,dict) or set(bindings)!=set(required):
        raise ValueError("engine_input_bindings must contain exactly the four engine namespaces")
    for engine in required:
        b=bindings[engine]
        if set(b)!={"run1_sha256","run2l_sha256","run1_evidence_record_ids","run2l_evidence_record_ids"}:
            raise ValueError(f"{engine}: invalid input-binding schema")
        if b["run1_sha256"]!=_canonical_hash(payloads[engine]["run1"]) or b["run2l_sha256"]!=_canonical_hash(payloads[engine]["run2l"]):
            raise ValueError(f"{engine}: engine payload hash does not match the evidence manifest")
        allowed=set(consumers.get(engine,[]))
        for k in ("run1_evidence_record_ids","run2l_evidence_record_ids"):
            ids=b[k]
            if not isinstance(ids,list) or not ids or not set(ids).issubset(allowed):
                raise ValueError(f"{engine}: {k} must reference records assigned to this consumer")


def _validate_model_source_links(manifest, pathway_signals, event_models, stateful_configs):
    source_map={x.get("source_id"):x for x in manifest.get("sources",[]) if x.get("source_id")}
    for sig in pathway_signals:
        src=source_map.get(sig.source_id)
        if not src or src.get("url")!=sig.source_url:
            raise ValueError(f"pathway source {sig.source_id} is not bound to the evidence source ledger")
    for model in event_models:
        for profile in (model.home,model.away):
            for ev in (profile.access_per90,profile.chance_quality,profile.conversion_multiplier,profile.prevention):
                src=source_map.get(ev.source_id)
                if not src or src.get("url")!=ev.source_url:
                    raise ValueError(f"event-runtime source {ev.source_id} is not bound to the evidence source ledger")
        for intervention in model.interventions:
            src=source_map.get(intervention.source_id)
            if not src or src.get("url")!=intervention.source_url:
                raise ValueError(f"intervention source {intervention.source_id} is not bound to the evidence source ledger")
    for cfg in stateful_configs:
        for effect in cfg.effects:
            if effect.source_id not in source_map:
                raise ValueError(f"stateful effect source {effect.source_id} is not bound to the evidence source ledger")
        for intervention in cfg.interventions:
            if intervention.source_id not in source_map:
                raise ValueError(f"stateful intervention source {intervention.source_id} is not bound to the evidence source ledger")


def _history_windows_target_met(history: dict) -> bool:
    """Accept only four complete windows with explicit four-acquisition independence."""
    if not isinstance(history, dict):
        return False
    windows = history.get("windows") or {}
    independence = history.get("run_independence") or {}
    acquisition_ids = independence.get("acquisition_ids") if isinstance(independence, dict) else {}
    acquisition_ids = acquisition_ids if isinstance(acquisition_ids, dict) else {}
    keys = ("run1_home_all_venue", "run1_away_all_venue",
            "run2l_home_home", "run2l_away_away")
    run1_ids = {acquisition_ids.get(key) for key in keys[:2]}
    run2_ids = {acquisition_ids.get(key) for key in keys[2:]}
    all_ids = run1_ids | run2_ids
    independence_status = independence.get("status") if isinstance(independence, dict) else None
    api_four_request_proof = (
        independence_status == "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED"
        and len(all_ids) == 4 and None not in all_ids
    )
    fresh_two_run_snapshot_proof = (
        independence_status == "TWO_FRESH_OPENLIGADB_RUN_SNAPSHOTS_VERIFIED"
        and independence.get("fallback_run_snapshots_separate") is True
        and independence.get("cached_snapshot_replay_used") is False
        and len(run1_ids) == 1 and len(run2_ids) == 1
        and None not in all_ids and run1_ids.isdisjoint(run2_ids)
    )
    modern_proof = (
        isinstance(independence, dict)
        and independence.get("run2l_not_derived_from_run1") is True
        and (api_four_request_proof or fresh_two_run_snapshot_proof)
    )
    legacy_ids = {
        windows.get(key, {}).get("acquisition_id")
        for key in ("run1_home_all_venue", "run1_away_all_venue",
                    "run2l_home_home", "run2l_away_away")
        if isinstance(windows.get(key), dict)
    }
    legacy_proof = (
        history.get("run1_run2l_independence")
        == "FOUR_SEPARATE_PROVIDER_ACQUISITIONS_VERIFIED"
        and len(legacy_ids) == 4 and None not in legacy_ids
    )
    if not (modern_proof or legacy_proof):
        return False
    required = ("run1_home_all_venue", "run1_away_all_venue",
                "run2l_home_home", "run2l_away_away")
    def count(window):
        if not isinstance(window, dict):
            return None
        value = window.get("count", window.get("sample_count"))
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    return all(count(windows.get(key)) is not None and count(windows.get(key)) >= 5
               for key in required)


def _resolve_final_reconstruction_target(args: dict, fixture: dict) -> dict:
    """Resolve only explicit registry mappings or explicit folders; never fuzzy-match leagues."""
    folder = args.get("competition_folder")
    resolution = None
    if not folder and args.get("league_code"):
        resolution = resolve_open_matchday_folder(args["league_code"])
        folder = resolution.get("competition_folder")
    season_code = args.get("season_code")
    if not season_code:
        season = (fixture.get("competition") or {}).get("season")
        if isinstance(season, int) and not isinstance(season, bool) and 2000 <= season <= 2100:
            season_code = str(season)
    return {
        "competition_folder": folder,
        "season_code": season_code,
        "resolution": resolution or {
            "status": "DIRECT_FOLDER_ACCEPTED" if folder else "EXPLICIT_MAPPING_NOT_SUPPLIED",
            "competition_folder": folder,
        },
    }


def execute_analyst_packages(args: dict) -> dict:
    """Validate ChatGPT-authored independent evidence packages, bind their features
    to exact engine payload fields, then execute the existing four-engine boundary.
    """
    required = {"fixture", "run1_package", "run2l_package", "engine_execution"}
    if not isinstance(args, dict) or set(args) != required:
        raise ValueError(f"arguments must contain exactly: {sorted(required)}")
    fixture = args["fixture"]
    run1, run2l = args["run1_package"], args["run2l_package"]
    execution = args["engine_execution"]
    if not isinstance(execution, dict):
        raise ValueError("engine_execution must be an object")
    manifest = execution.get("evidence_manifest")
    if not isinstance(manifest, dict):
        raise ValueError("engine_execution.evidence_manifest is required")
    manifest_fixture = manifest.get("fixture") or {}
    for key in ("home", "away", "kickoff_utc"):
        if fixture.get(key) != manifest_fixture.get(key):
            raise ValueError(f"fixture mismatch between analyst packages and engine manifest: {key}")
    pair = validate_independent_pair(run1, run2l, fixture)

    engine_payloads = {
        "native_score_core": {"run1": execution.get("native_run1"), "run2l": execution.get("native_run2l")},
        "scoring_conceding_pathways": {
            "run1": {"config": execution.get("pathway_run1"), "signals": execution.get("pathway_run1_signals")},
            "run2l": {"config": execution.get("pathway_run2l"), "signals": execution.get("pathway_run2l_signals")},
        },
        "event_player_coach_bench_runtime": {"run1": execution.get("event_run1"), "run2l": execution.get("event_run2l")},
        "stateful_tactical_mc": {"run1": execution.get("stateful_run1"), "run2l": execution.get("stateful_run2l")},
    }
    run_binding_qc = {
        "RUN1": validate_package_engine_bindings(run1, engine_payloads),
        "RUN2L": validate_package_engine_bindings(run2l, engine_payloads),
    }

    source_map = {x.get("source_id"): x for x in manifest.get("sources", []) if isinstance(x, dict)}
    manifest_record_ids = {x.get("record_id") for x in manifest.get("evidence_records", []) if isinstance(x, dict)}
    recent = manifest.get("recent_matches") or {}
    sample_map = {
        "RUN1": {"home_recent": "home_team_all_venue", "away_recent": "away_team_all_venue"},
        "RUN2L": {"home_team_home": "home_team_home", "away_team_away": "away_team_away"},
    }
    for label, package in (("RUN1", run1), ("RUN2L", run2l)):
        if not set(package["evidence_record_ids"]).issubset(manifest_record_ids):
            raise ValueError(f"{label}: analyst evidence IDs are not all present in the engine evidence manifest")
        for source in package["source_ledger"]:
            actual = source_map.get(source["source_id"])
            if not actual:
                raise ValueError(f"{label}: source {source['source_id']} is absent from engine manifest")
            if actual.get("url") != source["url"] or actual.get("payload_sha256") != source["payload_sha256"]:
                raise ValueError(f"{label}: source URL/hash differs between analyst package and engine manifest")
            if actual.get("retrieved_at") != source["retrieved_at_utc"] or actual.get("published_at") != source["published_at_utc"]:
                raise ValueError(f"{label}: source timestamps differ between analyst package and engine manifest")
        for package_key, manifest_key in sample_map[label].items():
            package_rows = {x["match_id"]: x for x in package["samples"][package_key]}
            manifest_rows = {x["match_id"]: x for x in recent.get(manifest_key, [])}
            if not set(package_rows).issubset(set(manifest_rows)):
                raise ValueError(f"{label}: sample {package_key} is not fully represented in engine manifest {manifest_key}")
            for match_id, row in package_rows.items():
                target = manifest_rows[match_id]
                comparisons = {
                    "source_id": row["source_id"], "opponent": row["opponent"],
                    "result": row["result"], "venue": row["venue"],
                    "date": row["match_utc"],
                }
                for field, expected in comparisons.items():
                    actual = target.get(field) if field != "date" else target.get("date") or target.get("kickoff_utc")
                    if field == "date":
                        try:
                            actual_dt = datetime.fromisoformat(str(actual).replace("Z", "+00:00")).astimezone(timezone.utc)
                            expected_dt = datetime.fromisoformat(str(expected).replace("Z", "+00:00")).astimezone(timezone.utc)
                            equal = actual_dt == expected_dt
                        except Exception:
                            equal = False
                    else:
                        equal = actual == expected
                    if not equal:
                        raise ValueError(f"{label}:{match_id}: {field} differs between analyst package and engine manifest")
        consumers = manifest.get("engine_consumers") or {}
        bindings = manifest.get("engine_input_bindings") or {}
        run_key = "run1" if label == "RUN1" else "run2l"
        for parameter in package["parameters"]:
            if parameter.get("consumption") != "ENGINE_INPUT" or parameter.get("status") == "UNKNOWN":
                continue
            for binding in parameter.get("engine_bindings", []):
                engine = binding["engine"]
                if not set(parameter["evidence_record_ids"]).issubset(set(consumers.get(engine, []))):
                    raise ValueError(f"{label}:{parameter['parameter_id']}: evidence records are not assigned to {engine}")
                bound_ids = bindings.get(engine, {}).get(f"{run_key}_evidence_record_ids", [])
                if not set(parameter["evidence_record_ids"]).issubset(set(bound_ids)):
                    raise ValueError(f"{label}:{parameter['parameter_id']}: engine input binding omits parameter evidence IDs")

    result = execute_tool(execution)
    return {
        "status": "CHATGPT_ANALYST_PACKAGES_VALIDATED_AND_FOUR_ENGINE_EXECUTION_RETURNED",
        "run1_package_id": pair["run1"]["package_id"],
        "run2l_package_id": pair["run2l"]["package_id"],
        "run1_engine_binding_qc": run_binding_qc["RUN1"],
        "run2l_engine_binding_qc": run_binding_qc["RUN2L"],
        "execution_result": result,
        "execution_claim": "FOUR_ENGINE_EXECUTION_RETURNED_BY_THIS_SERVER_REQUEST",
    }


def execute_tool(args: dict) -> dict:
    required={"evidence_manifest","native_run1","native_run2l","pathway_run1","pathway_run1_signals",
      "pathway_run2l","pathway_run2l_signals","event_run1","event_run2l","stateful_run1","stateful_run2l"}
    optional={"fusion_calibration_artifact"}
    if not isinstance(args,dict) or not required.issubset(args) or not set(args).issubset(required | optional):
        raise ValueError(f"arguments must contain required keys {sorted(required)} and only optional key {sorted(optional)}")
    native1=_run_config(args["native_run1"]); native2=_run_config(args["native_run2l"])
    path1=_run_config(args["pathway_run1"]); path2=_run_config(args["pathway_run2l"])
    sig1=[_pathway_signal(x) for x in args["pathway_run1_signals"]]; sig2=[_pathway_signal(x) for x in args["pathway_run2l_signals"]]
    event1=_event_model(args["event_run1"]); event2=_event_model(args["event_run2l"])
    state1=_match_config(args["stateful_run1"]); state2=_match_config(args["stateful_run2l"])
    payloads={
      "native_score_core":{"run1":native1,"run2l":native2},
      "scoring_conceding_pathways":{"run1":{"config":path1,"signals":sig1},"run2l":{"config":path2,"signals":sig2}},
      "event_player_coach_bench_runtime":{"run1":event1,"run2l":event2},
      "stateful_tactical_mc":{"run1":state1,"run2l":state2}}
    manifest=args["evidence_manifest"]
    _validate_input_bindings(manifest,payloads)
    _validate_model_source_links(manifest,[*sig1,*sig2],[event1,event2],[state1,state2])
    result=execute_integrated_engines(
      evidence_manifest=manifest,
      native_run1=native1,native_run2l=native2,
      pathway_run1=path1,pathway_run1_signals=sig1,
      pathway_run2l=path2,pathway_run2l_signals=sig2,
      event_run1=event1,event_run2l=event2,
      stateful_run1=state1,stateful_run2l=state2,
      fusion_calibration_artifact=args.get("fusion_calibration_artifact"))
    return json.loads(json.dumps(result,default=lambda o:o.__dict__ if hasattr(o,"__dict__") else str(o),allow_nan=False))


def _build_acquired_tactical_diagnostics(history: dict) -> dict:
    """Automatically derive tactical/behavioral diagnostics from acquired windows.

    This is deliberately descriptive-only: incomplete event timelines remain
    partial, and no uncalibrated feature is promoted into forecast engine inputs.
    """
    windows = history.get("windows") if isinstance(history, dict) else None
    if not isinstance(windows, dict):
        return {"status": "UNKNOWN_NO_ACQUIRED_WINDOWS", "forecast_effect_status": "NOT_CONSUMED"}
    keys = ("run1_home_all_venue", "run1_away_all_venue",
            "run2l_home_home", "run2l_away_away")
    normalized = {}
    counts = {}
    for key in keys:
        window = windows.get(key) or {}
        rows = window.get("matches", []) if isinstance(window, dict) else []
        if not isinstance(rows, list):
            rows = []
        counts[key] = len(rows)
        normalized[key] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = dict(row)
            if item.get("opponent_team_id") is None:
                item["opponent_team_id"] = item.get("opponent_id")
            if item.get("evidence_record_id") is None and item.get("source_id") and item.get("match_id"):
                # Deterministic record locator derived from the provider source
                # and match identity; it does not imply missing events exist.
                item["evidence_record_id"] = f"{item['source_id']}:{item['match_id']}"
            if item.get("events") is None:
                item["events"] = []
            if item.get("events_complete") is not True:
                item["events_complete"] = False
            # Provider IDs can be JSON integers in event rows and strings in
            # normalized match rows. Canonicalize identity types before joins.
            if item.get("team_id") is not None:
                item["team_id"] = str(item["team_id"])
            if item.get("opponent_team_id") is not None:
                item["opponent_team_id"] = str(item["opponent_team_id"])
            if isinstance(item.get("events"), list):
                item["events"] = [
                    ({**event, "team_id": str(event["team_id"])}
                     if isinstance(event, dict) and event.get("team_id") is not None
                     else event)
                    for event in item["events"]
                ]
            normalized[key].append(item)
    if any(counts[key] < 5 for key in keys):
        return {
            "status": "PARTIAL_INSUFFICIENT_FIVE_MATCH_WINDOWS",
            "window_counts": counts,
            "run1": {"status": "NOT_EXECUTED_INSUFFICIENT_WINDOWS"},
            "run2l": {"status": "NOT_EXECUTED_INSUFFICIENT_WINDOWS"},
            "run2l_behavior": {"status": "NOT_EXECUTED_INSUFFICIENT_WINDOWS"},
            "forecast_effect_status": "NOT_CONSUMED",
            "unknown_policy": "No padding, zero-fill, or cross-run borrowing; preserve acquired rows and UNKNOWN fields.",
        }
    run1_samples = {
        "home_recent": normalized["run1_home_all_venue"][:5],
        "away_recent": normalized["run1_away_all_venue"][:5],
    }
    run2l_samples = {
        "home_team_home": normalized["run2l_home_home"][:5],
        "away_team_away": normalized["run2l_away_away"][:5],
    }
    try:
        run1 = build_tactical_features("RUN1", run1_samples)
        run2l = build_tactical_features("RUN2L", run2l_samples)
        behavior = build_run2l_behavior_features(
            run2l_samples["home_team_home"], run2l_samples["away_team_away"])
    except (ValueError, TypeError, KeyError) as exc:
        return {
            "status": "PARTIAL_TACTICAL_DERIVATION_REJECTED",
            "window_counts": counts,
            "reason": f"{type(exc).__name__}: {str(exc)[:300]}",
            "forecast_effect_status": "NOT_CONSUMED",
        }
    complete = all(x.get("status") == "VERIFIED_DERIVED"
                   for x in (run1, run2l, behavior))
    return {
        "status": "BOTH_RUNS_AND_RUN2L_BEHAVIOR_DERIVED" if complete
                  else "PARTIAL_EVENT_OR_SCORE_STATE_COVERAGE",
        "window_counts": counts,
        "run1": run1,
        "run2l": run2l,
        "run2l_behavior": behavior,
        "forecast_effect_status": "DESCRIPTIVE_ONLY_NOT_NUMERICALLY_CONSUMED",
        "release_eligible": False,
        "unknown_policy": "Missing event, player, lineup, coach, and score-state observations remain UNKNOWN; no imputation.",
    }




def _safe_professional_acquisition(*, fixture: dict, season: int | None,
                                   timeout_seconds: float) -> dict:
    """Convert provider failures into explicit partial evidence, not a global stop."""
    try:
        return acquire_professional_evidence(
            fixture=fixture, season=season, timeout_seconds=timeout_seconds)
    except Exception as exc:
        reason = str(exc)[:500]
        lowered = reason.casefold()
        rate_limited = any(token in lowered for token in (
            "429", "rate limit", "request limit", "too many requests", "quota"))
        return {
            "contract": "58321", "amendment": "AMD294",
            "status": "PROFESSIONAL_ACQUISITION_FAILED",
            "windows": {}, "features": {"status": "UNKNOWN_ACQUISITION_FAILED"},
            "api_football_rate_limit_detected": rate_limited,
            "acquisition_error": {
                "type": type(exc).__name__, "reason": reason,
            },
            "release_eligible": False,
        }


def _safe_multi_provider_acquisition(**kwargs) -> dict:
    """Keep optional match enrichment isolated from historical acquisition."""
    try:
        return acquire_multi_provider_match_evidence(**kwargs)
    except Exception as exc:
        return {
            "status": "MULTI_PROVIDER_ENRICHMENT_FAILED",
            "provider_errors": [{
                "type": type(exc).__name__, "reason": str(exc)[:500],
            }],
            "release_eligible": False,
        }


def _attach_acquired_evidence_diagnostics(history: dict, *, home_team_id: int,
                                          away_team_id: int, kickoff_utc: str,
                                          timezone_name: str = "Europe/Amsterdam",
                                          timeout_seconds: float = 15.0) -> dict:
    """Select one complete independent evidence package and derive diagnostics.

    The professional and legacy packages are never blended. The legacy route
    runs only when the professional windows miss the four-window target and no
    API-Football quota/rate-limit response has already been observed.
    """
    professional_target_met = _history_windows_target_met(history)
    legacy_history = None
    legacy_error = None
    if not professional_target_met and not history.get("api_football_rate_limit_detected", False):
        try:
            legacy_history = acquire_independent_recent_windows(
                home_team_id=int(home_team_id), away_team_id=int(away_team_id),
                kickoff_utc=kickoff_utc, timezone_name=timezone_name,
                timeout_seconds=float(timeout_seconds))
        except Exception as exc:
            legacy_error = {
                "status": "LEGACY_RECOVERY_FAILED",
                "error_type": type(exc).__name__,
                "reason": str(exc)[:300],
            }
    legacy_target_met = _history_windows_target_met(legacy_history or {})
    selected = (history if professional_target_met else
                legacy_history if legacy_target_met else history)
    diagnostics = _build_acquired_tactical_diagnostics(selected)
    return {
        "professional_target_met": professional_target_met,
        "legacy_target_met": legacy_target_met,
        "legacy_independent_history_fallback": legacy_history,
        "legacy_independent_history_error": legacy_error,
        "automated_tactical_diagnostics": diagnostics,
        "history_window_selection": {
            "selected_for_tactical_diagnostics": (
                "AMD294_PROFESSIONAL_EVIDENCE" if professional_target_met
                else "AMD283_LEGACY_INDEPENDENT_RECOVERY" if legacy_target_met
                else "NO_COMPLETE_FOUR_WINDOW_SOURCE"),
            "windows_blended": False,
            "professional_windows_retained": True,
            "legacy_windows_retained_separately": legacy_history is not None,
        },
    }


TOOLS=[
 { "name":"contract58321_acquire_independent_run",
   "description":"AMD273/AMD331 native one-run-at-a-time acquisition entry point. RUN1 acquisition is committed to PostgreSQL only when both five-match windows meet target. RUN2L is acquired only after a server-persisted Run1 four-engine execution, calibrated and HMAC-attested freeze, and complete postmortem. Caller-supplied freeze/postmortem JSON never authorizes RUN2L. Acquisition alone never releases a forecast.",
   "inputSchema":{"type":"object","properties":{
     "fixture":{"type":"object","properties":{"fixture_id":{"type":"string","minLength":1},"kickoff_utc":{"type":"string"},"home_team_id":{"type":"integer","minimum":1},"away_team_id":{"type":"integer","minimum":1}},"required":["fixture_id","kickoff_utc","home_team_id","away_team_id"],"additionalProperties":True},
     "run_label":{"type":"string","enum":["RUN1","RUN2L"]},
     "season":{"type":"integer","minimum":2000},
     "timeout_seconds":{"type":"number","minimum":1,"maximum":60},
     "run1_freeze":{"type":"object"},
     "run1_postmortem":{"type":"object"}
   },"required":["fixture","run_label"],"additionalProperties":False}},
 { "name":"contract58321_execute_staged_engine_run",
   "description":"AMD331 server-side one-run numerical execution. Requires a persisted acquisition stage and exact acquisition_id binding. Executes all four engines for exactly one run. RUN2L selection is loaded from the server-persisted Run1 freeze, never accepted from caller input. Typed engine payloads remain provenance-gated; this tool does not claim an automatic raw-evidence feature builder or forecast-release authority.",
   "inputSchema":{"type":"object","properties":{
     "fixture_id":{"type":"string","minLength":1},
     "run_label":{"type":"string","enum":["RUN1","RUN2L"]},
     "evidence_manifest":{"type":"object"},
     "native_config":{"type":"object"},
     "pathway_config":{"type":"object"},
     "pathway_signals":{"type":"array","items":{"type":"object"}},
     "event_model":{"type":"object"},
     "stateful_config":{"type":"object"}
   },"required":["fixture_id","run_label","evidence_manifest","native_config","pathway_config","pathway_signals","event_model","stateful_config"],"additionalProperties":False}},
 { "name":"contract58321_freeze_run1",
   "description":"AMD331: compute the Run1 Scientific Fusion decision from persisted four-engine output and a validated chronological calibration artifact, then commit a server-authenticated immutable freeze. A valid HMAC from the configured trusted calibration signer is mandatory; caller JSON alone cannot authorize Run2-L.",
   "inputSchema":{"type":"object","properties":{
     "fixture_id":{"type":"string","minLength":1},
     "calibration_artifact":{"type":"object"},
     "server_attestation_hmac":{"type":"string","minLength":64,"maxLength":64}
   },"required":["fixture_id","calibration_artifact","server_attestation_hmac"],"additionalProperties":False}},
 { "name":"contract58321_commit_run1_postmortem",
   "description":"AMD331: append the complete Run1 postmortem to durable PostgreSQL lifecycle state. Requires a previously committed server-authenticated Run1 freeze and every mandatory review domain.",
   "inputSchema":{"type":"object","properties":{
     "fixture_id":{"type":"string","minLength":1},
     "postmortem":{"type":"object"}
   },"required":["fixture_id","postmortem"],"additionalProperties":False}},
 { "name":"contract58321_lifecycle_status",
   "description":"AMD331: read-only audit view of the durable PostgreSQL lifecycle state and append-only transition ledger for one fixture. Does not mutate state or authorize a forecast.",
   "inputSchema":{"type":"object","properties":{"fixture_id":{"type":"string","minLength":1}},"required":["fixture_id"],"additionalProperties":False}},
 { "name":"contract58321_discover_and_acquire_match",
   "description":"Resolve an upcoming fixture only. It deliberately does not acquire history: the former combined four-window acquisition violated the mandatory Run1-analysis-freeze-postmortem-before-Run2-L sequence. After a unique fixture is resolved, call contract58321_acquire_independent_run with RUN1. RUN2L remains blocked until server-authenticated Run1 state and the sequential coordinator are connected. This tool never executes engines or releases a forecast.",
   "inputSchema":{"type":"object","properties":{
     "home_team_name":{"type":"string","minLength":3},
     "away_team_name":{"type":"string","minLength":3},
     "timezone_name":{"type":"string","default":"Europe/Amsterdam"},
     "days_ahead":{"type":"integer","minimum":1,"maximum":120},
     "timeout_seconds":{"type":"number","minimum":1,"maximum":60},
     "competition_folder":{"type":"string","minLength":1},
     "league_code":{"type":"string","minLength":1},
     "league_shortcut":{"type":"string","minLength":1},
     "season_code":{"type":"string","pattern":"^[0-9]{4}$"}
   },"required":["home_team_name","away_team_name"],"additionalProperties":False}},

 { "name":"contract58321_acquire_professional_evidence",
   "description":"AMD294 professional evidence brain: independently acquire four Run1/Run2-L recent-history windows, enrich up to five matches per window with API-Football statistics/events/lineups/player minutes when configured, and use two fresh OpenLigaDB results-only snapshots as a free fallback. Returns provenance hashes, player/lineup/coach diagnostics, automatically derived Run1/Run2-L tactical and Run2-L behavioral diagnostics, explicit UNKNOWNs, and an isolated AMD283 recovery path if the professional acquisition misses its four-window target. Does not execute the four forecast engines, calibrate coefficients or release predictions.",
   "inputSchema":{"type":"object","properties":{
     "fixture_id":{"type":"string"},
     "kickoff_utc":{"type":"string"},
     "home_team_id":{"type":"integer","minimum":1},
     "away_team_id":{"type":"integer","minimum":1},
     "home_team_name":{"type":"string","minLength":1},
     "away_team_name":{"type":"string","minLength":1},
     "league_shortcut":{"type":"string","minLength":1},
     "season":{"type":"integer","minimum":2000},
     "timeout_seconds":{"type":"number","minimum":1,"maximum":60}
   },"required":["kickoff_utc"],"additionalProperties":False}},
 { "name":"contract58321_build_dual_run_draw_state_configs",
   "description":"AMD288 bridge: derive AMD270 draw-state features from five complete, source-linked event timelines for each of RUN1 home/away and independent RUN2-L home-home/away-away. Requires exact match/source/evidence-record linkage plus separate six-parameter chronological coefficient registries for BOTH runs. Returns stateful MatchConfig inputs only when both registries beat baseline Brier and LogLoss on chronological holdouts. Never fabricates event timelines or coefficients and never authorizes final 1X2/Double Chance release.",
   "inputSchema":{"type":"object","properties":{
     "kickoff_utc":{"type":"string"},
     "run1_home":{"type":"array","minItems":5,"items":{"type":"object"}},
     "run1_away":{"type":"array","minItems":5,"items":{"type":"object"}},
     "run2l_home_home":{"type":"array","minItems":5,"items":{"type":"object"}},
     "run2l_away_away":{"type":"array","minItems":5,"items":{"type":"object"}},
     "evidence_manifest":{"type":"object"},
     "run1_registry":{"type":"array","items":{"type":"object"}},
     "run2l_registry":{"type":"array","items":{"type":"object"}},
     "run1_home_lambda":{"type":"number","exclusiveMinimum":0},
     "run1_away_lambda":{"type":"number","exclusiveMinimum":0},
     "run2l_home_lambda":{"type":"number","exclusiveMinimum":0},
     "run2l_away_lambda":{"type":"number","exclusiveMinimum":0},
     "simulations":{"type":"integer","minimum":1,"maximum":1000000}
   },"required":["kickoff_utc","run1_home","run1_away","run2l_home_home","run2l_away_away","evidence_manifest","run1_registry","run2l_registry","run1_home_lambda","run1_away_lambda","run2l_home_lambda","run2l_away_lambda"],"additionalProperties":False}},
 { "name":"contract58321_execute_analyst_packages",
   "description":"LOCKED by AMD328: caller-supplied analyst packages are not an authorized sequential native acquisition route. No forecast executes through this tool until the mandatory coordinator is wired and accepted.",
   "inputSchema":{"type":"object","properties":{
     "fixture":{"type":"object","properties":{"home":{"type":"string"},"away":{"type":"string"},"kickoff_utc":{"type":"string"}},"required":["home","away","kickoff_utc"]},
     "run1_package":{"type":"object"},"run2l_package":{"type":"object"},"engine_execution":{"type":"object"}
   },"required":["fixture","run1_package","run2l_package","engine_execution"],"additionalProperties":False}},
 {"name":"contract58321_health","description":"Read-only readiness and version check for the Contract 58321 four-engine service. Does not imply live data availability.","inputSchema":{"type":"object","properties":{},"additionalProperties":False}},
 {"name":"contract58321_execute_match","description":"LOCKED by AMD328: direct caller-supplied engine payloads bypass the required native sequential acquisition, Run1 freeze, postmortem, and independent Run2-L lifecycle. No forecast executes through this tool.","inputSchema":{"type":"object","properties":{"evidence_manifest":{"type":"object"},"native_run1":{"type":"object"},"native_run2l":{"type":"object"},"pathway_run1":{"type":"object"},"pathway_run1_signals":{"type":"array","items":{"type":"object"}},"pathway_run2l":{"type":"object"},"pathway_run2l_signals":{"type":"array","items":{"type":"object"}},"event_run1":{"type":"object"},"event_run2l":{"type":"object"},"stateful_run1":{"type":"object"},"stateful_run2l":{"type":"object"}},"required":["evidence_manifest","native_run1","native_run2l","pathway_run1","pathway_run1_signals","pathway_run2l","pathway_run2l_signals","event_run1","event_run2l","stateful_run1","stateful_run2l"],"additionalProperties":False}},
 {"name":"contract58321_acquire_team_form","description":"Fetch up to five recent eligible home matches for the home team and five recent eligible away matches for the away team from football-data.org v4. Requires FOOTBALL_DATA_TOKEN and team IDs. Results-only evidence; never claims lineups, player data, tactical stats or an exact T-10 snapshot.","inputSchema":{"type":"object","properties":{"home_team_id":{"type":"integer","minimum":1},"away_team_id":{"type":"integer","minimum":1},"kickoff_utc":{"type":"string"}},"required":["home_team_id","away_team_id","kickoff_utc"],"additionalProperties":False}},
 {"name":"contract58321_execute_amd257_by_team_names","description":"LOCKED by AMD328: results-only AMD257 prediction is not an authorized full four-engine sequential forecast route. Use acquisition/diagnostic tools only; no forecast is released.","inputSchema":{"type":"object","properties":{"home_team_name":{"type":"string","minLength":1},"away_team_name":{"type":"string","minLength":1},"league_shortcut":{"type":"string","minLength":1},"season":{"type":"integer","minimum":2000},"kickoff_utc":{"type":"string"},"mc_samples":{"type":"integer","minimum":1000,"maximum":1000000}},"required":["home_team_name","away_team_name","league_shortcut","season"],"additionalProperties":False}},
 {"name":"contract58321_execute_amd257_prediction","description":"LOCKED by AMD328: results-only AMD257 prediction is not an authorized full four-engine sequential forecast route. Use acquisition/diagnostic tools only; no forecast is released.","inputSchema":{"type":"object","properties":{"home_team_id":{"type":"integer","minimum":1},"away_team_id":{"type":"integer","minimum":1},"kickoff_utc":{"type":"string"},"league_shortcut":{"type":"string","minLength":1},"season":{"type":"integer","minimum":2000},"mc_samples":{"type":"integer","minimum":1000,"maximum":1000000}},"required":["home_team_id","away_team_id","kickoff_utc","league_shortcut","season"],"additionalProperties":False}},
 {"name":"contract58321_acquire_openligadb_league","description":"Fetch fixtures and published match results from the free, unauthenticated OpenLigaDB API for a league season. Community-maintained data; results/fixtures only, not T-10 evidence, lineups, xG or tactical data.","inputSchema":{"type":"object","properties":{"league_shortcut":{"type":"string","minLength":1},"season":{"type":"integer","minimum":2000}},"required":["league_shortcut","season"],"additionalProperties":False}},
 {"name":"contract58321_build_free_match_features","description":"Acquire five recent home matches for the home team and five recent away matches for the away team from free OpenLigaDB data; also build recent all-venue Run1 samples and transparent results-only derived features. No token required. Not a four-engine tactical prediction and not exact T-10 evidence.","inputSchema":{"type":"object","properties":{"home_team_name":{"type":"string","minLength":1},"away_team_name":{"type":"string","minLength":1},"league_shortcut":{"type":"string","minLength":1},"season":{"type":"integer","minimum":2000},"kickoff_utc":{"type":"string"}},"required":["home_team_name","away_team_name","league_shortcut","season","kickoff_utc"],"additionalProperties":False}},
 {"name":"contract58321_acquire_open_matchday_features","description":"Acquire keyless daily CSV results and available team/match stats from Open-Matchday. Supply either an exact competition_folder or a known league_code alias (e.g. ita_serie_c_group_a, por_liga_3, esp_primera_federacion_group_1, tur_1_lig, bra_serie_a, usa_mls). Five matches per window is the target; one to four real records are returned as PARTIAL with elevated uncertainty, while empty windows remain UNKNOWN. Daily historical data only; same-day rows excluded conservatively; no exact stadium-local T-10, no live feed, and player/coach/event coverage varies by competition. Free for informational/research non-commercial use under upstream terms.","inputSchema":{"type":"object","properties":{"competition_folder":{"type":"string","pattern":"^[A-Za-z0-9_-]+$"},"league_code":{"type":"string","minLength":1},"season_code":{"type":"string","pattern":"^\\d{4}$"},"home_team":{"type":"string","minLength":1},"away_team":{"type":"string","minLength":1},"kickoff_utc":{"type":"string"},"timeout_seconds":{"type":"number","minimum":1,"maximum":60}},"required":["season_code","home_team","away_team","kickoff_utc"],"anyOf":[{"required":["competition_folder"]},{"required":["league_code"]}],"additionalProperties":False}},
 {"name":"contract58321_acquire_multi_provider_match_evidence","description":"Acquire match evidence from free-tier API-Football (fixture, lineups, events/substitutions, statistics, injuries, player stats and coaches) and optional PitchAPI (lineups, shot-level xG, events, player stats and advanced metrics) plus no-key historical StatsBomb Open Data (events and lineups for selected published competitions). Requires API provider keys in Render secret environment variables; never returns keys. Missing credentials and coverage gaps remain UNKNOWN. Does not execute predictions or assert exact T-10.","inputSchema":{"type":"object","properties":{"api_football_fixture_id":{"type":"integer","minimum":1},"home_team_id":{"type":"integer","minimum":1},"away_team_id":{"type":"integer","minimum":1},"season":{"type":"integer","minimum":2000},"pitchapi_match_id":{"type":"string","minLength":1},"statsbomb_competition_id":{"type":"integer","minimum":1},"statsbomb_season_id":{"type":"integer","minimum":1},"statsbomb_match_id":{"type":"integer","minimum":1},"timeout_seconds":{"type":"number","minimum":1,"maximum":60}},"required":["api_football_fixture_id","home_team_id","away_team_id","season"],"additionalProperties":False}} ,
 {"name":"contract58321_analyze_run2l_behavior","description":"Derive auditable Run2-L behavioral features from five recent home-team home matches and five recent away-team away matches. Each match must include match_id, venue, team_id, evidence_record_id, events_complete=true and complete events with minute, team_id, type, score_home and score_away. Explicit goal score_state_before/after, xG and attacking change_direction are used only when present. Possession alone is never treated as intent. Incomplete event timelines return PARTIAL without zero-filling.","inputSchema":{"type":"object","properties":{"home_team_home":{"type":"array","minItems":5,"items":{"type":"object"}},"away_team_away":{"type":"array","minItems":5,"items":{"type":"object"}}},"required":["home_team_home","away_team_away"],"additionalProperties":False}},
 {"name":"contract58321_build_dual_run_tactical_features","description":"Mandatory two-team tactical evidence analysis for both Run1 (five recent all-venue matches per team) and independent Run2-L (five recent home-team home matches plus five recent away-team away matches). Derives attack mechanisms, opponent concessions, score-state response/protection, tactical substitutions/formation changes, attack-vulnerability interactions, and optional direct head-to-head mechanisms. Numeric features remain descriptive until chronological coefficients are independently validated and consumed; this tool does not run the four prediction engines.","inputSchema":{"type":"object","properties":{"run1_samples":{"type":"object","properties":{"home_recent":{"type":"array","minItems":5,"items":{"type":"object"}},"away_recent":{"type":"array","minItems":5,"items":{"type":"object"}},"head_to_head":{"type":"array","minItems":1,"items":{"type":"object"}}},"required":["home_recent","away_recent"],"additionalProperties":False},"run2l_samples":{"type":"object","properties":{"home_team_home":{"type":"array","minItems":5,"items":{"type":"object"}},"away_team_away":{"type":"array","minItems":5,"items":{"type":"object"}},"head_to_head":{"type":"array","minItems":1,"items":{"type":"object"}}},"required":["home_team_home","away_team_away"],"additionalProperties":False}},"required":["run1_samples","run2l_samples"],"additionalProperties":False}},
 {"name":"contract58321_collect_historical_xg","description":"AMD305: automatically collect historical shot-level xG from the free, keyless StatsBomb Open Data repository for one explicit competition and season. Performs separate fresh Run1 and Run2-L acquisition passes; Run1 uses all venues, Run2-L uses home-only for the home team and away-only for the away team. Preserves raw payload hashes, source IDs, retrieval times, date-only precision and missing xG as UNKNOWN. Coverage is limited to published StatsBomb competitions; this tool does not train a leakage-safe retrospective model or execute the four forecast engines.","inputSchema":{"type":"object","properties":{"home_team_name":{"type":"string","minLength":1},"away_team_name":{"type":"string","minLength":1},"kickoff_utc":{"type":"string"},"competition_name":{"type":"string","minLength":1},"season_name":{"type":"string","minLength":1},"max_matches":{"type":"integer","minimum":5,"maximum":20},"timeout_seconds":{"type":"number","minimum":1,"maximum":60}},"required":["home_team_name","away_team_name","kickoff_utc","competition_name","season_name"],"additionalProperties":False}},
 {"name":"contract58321_train_xg_coefficients","description":"AMD303: build past-only xG/shots features and independently train Run1 and Run2-L coefficient registries from real provenance-bearing historical provider rows. Requires at least 200 chronological training rows and 100 later holdout rows per run; only coefficients beating results-only Brier and LogLoss are returned. Synthetic/estimated rows and late-published evidence are rejected. This does not acquire provider data automatically or authorize live prediction release.","inputSchema":{"type":"object","properties":{"matches":{"type":"array","minItems":1,"items":{"type":"object"}},"kickoff_utc":{"type":"string"},"max_history":{"type":"integer","minimum":5,"maximum":30},"ridge":{"type":"number","minimum":0}},"required":["matches","kickoff_utc"],"additionalProperties":False}},
 {"name":"contract58321_apply_xg_registry","description":"AMD303: apply a single independently holdout-validated Run1 or Run2-L xG coefficient registry to separately supplied scope features. Returns numerical home/away xG rates. Registry rows must include validated status and independent model identities. Does not itself execute all four engines.","inputSchema":{"type":"object","properties":{"registry":{"type":"array","minItems":1,"items":{"type":"object"}},"run_id":{"type":"string","enum":["RUN1","RUN2L"]},"home_features":{"type":"object"},"away_features":{"type":"object"}},"required":["registry","run_id","home_features","away_features"],"additionalProperties":False}},
 {"name":"contract58321_train_draw_calibration","description":"AMD303: independently train chronological binary draw-calibration models for Run1 and Run2-L from real, complete, source-backed event-derived pre-match features. Requires at least 200 train and 100 later holdout rows per run, with availability no later than each target kickoff. Emits immutable row-level holdout artifacts and six-parameter registries only when Brier and LogLoss both beat the prevalence baseline. Binary draw calibration alone does not validate full 1X2 or authorize Double Chance.","inputSchema":{"type":"object","properties":{"run1_rows":{"type":"array","items":{"type":"object"}},"run2l_rows":{"type":"array","items":{"type":"object"}},"kickoff_utc":{"type":"string"}},"required":["run1_rows","run2l_rows","kickoff_utc"],"additionalProperties":False}},
 {"name":"contract58321_archive_forecast","description":"AMD303: append an immutable forecast, both independent run outputs and evidence manifest to the configured PostgreSQL archive, then read back and verify payload hashes. Requires CONTRACT58321_ARCHIVE_DATABASE_URL or DATABASE_URL. Does not claim restart survival until an external restart/redeploy probe passes.","inputSchema":{"type":"object","properties":{"forecast_id":{"type":"string","minLength":1},"fixture":{"type":"object"},"run1":{"type":"object"},"run2l":{"type":"object"},"manifest":{"type":"object"}},"required":["forecast_id","fixture","run1","run2l","manifest"],"additionalProperties":False}},
 {"name":"contract58321_archive_settlement","description":"AMD303: append and read-back verify the immutable actual result settlement for a previously archived forecast.","inputSchema":{"type":"object","properties":{"forecast_id":{"type":"string","minLength":1},"home_goals":{"type":"integer","minimum":0},"away_goals":{"type":"integer","minimum":0}},"required":["forecast_id","home_goals","away_goals"],"additionalProperties":False}},
 {"name":"contract58321_archive_durability_probe","description":"AMD303: verify PostgreSQL schema readiness and cross-connection read-after-write. This does not prove survival across a Render restart/redeploy; that requires an external restart check.","inputSchema":{"type":"object","properties":{},"additionalProperties":False}}
]


def _health():
    auth_configured = len(os.getenv("CONTRACT58321_MCP_BEARER_TOKEN", "")) >= 32
    return {"service":"contract58321","version":APP_VERSION,"mcp_authentication":"CONFIGURED" if auth_configured else "BLOCKED_SECRET_MISSING_OR_TOO_SHORT","transport":"MCP Streamable HTTP JSON-RPC POST","engines":["native_score_core","scoring_conceding_pathways","event_player_coach_bench_runtime","stateful_tactical_mc"],"execution":"available_when_complete_inputs_supplied","daily_fixture_capacity_target":30,"daily_fixture_capacity_validation":"SYNTHETIC_30_SEQUENTIAL_FIXTURES_PASS; LIVE_PROVIDER_AND_DEPLOYMENT_LOAD_NOT_VERIFIED","live_data_adapter":"OpenLigaDB_FREE_PUBLIC_RESULTS_ONLY_FIXTURES; Open-Matchday_KEYLESS_DAILY_MULTI_LEAGUE_RESULTS_AND_AVAILABLE_MATCH_STATS; StatsBomb_HISTORICAL_OPEN_DATA; API_FOOTBALL_AND_PITCHAPI_OPTIONAL_FREE_TIER_ADAPTERS",
            "api_football_key":"CONFIGURED" if os.getenv("API_FOOTBALL_KEY") else "MISSING",
            "pitchapi_key":"CONFIGURED" if os.getenv("PITCHAPI_API_KEY") else "MISSING",
            "football_data_token":"CONFIGURED" if os.getenv("FOOTBALL_DATA_TOKEN") else "MISSING",
            "t_minus_10_capture":"VALIDATOR_ONLY; AUTOMATED_EXACT_STADIUM_LOCAL_CAPTURE_NOT_IMPLEMENTED",
            "amd288_draw_state_engine_bridge":"REGISTERED; DUAL_RUN; EXACT_MATCH_SOURCE_AND_EVIDENCE_RECORD_LINEAGE; BOTH_CHRONOLOGICAL_REGISTRIES_REQUIRED; NO_RELEASE_AUTHORIZATION",
            "four_engine_feature_builder":"RESULTS_ONLY_FEATURE_BUILDER_AVAILABLE; ACQUIRED_RUN1_RUN2L_TACTICAL_AND_RUN2L_BEHAVIOR_DIAGNOSTICS_AUTO_EXECUTED; NOT_NUMERICALLY_BOUND_TO_FORECAST_ENGINE_INPUTS","run2l_behavior_engine":"ISOLATED_ANALYZER_ONLY; AUTO_DIAGNOSTIC_ON_ACQUIRED_RUN2L_WINDOWS; DESCRIPTIVE_ONLY_NOT_BOUND_TO_PRODUCTION_FOUR_ENGINE_EXECUTION","dual_run_tactical_builder":"AUTOMATICALLY_INVOKED_AFTER_EVIDENCE_ACQUISITION; BOTH_RUNS_SUPPORTED; DESCRIPTIVE_FEATURES_ONLY_PENDING_CHRONOLOGICAL_CALIBRATION_AND_NUMERIC_CONSUMPTION","amd263_dual_run_orchestrator":"ANALYST_PACKAGE_VALIDATION_AND_FOUR_ENGINE_EXECUTION_TOOL_REGISTERED; SOURCE_TO_FIXTURE_DISCOVERY_AND_MULTI_PROVIDER_ACQUISITION_ADDED; AUTOMATED_SOURCE_TO_FOUR_ENGINE_ORCHESTRATION_NOT_IMPLEMENTED","production_prediction_route":"AMD257_RESULTS_ONLY; FOUR_ENGINE_REAL_FIXTURE_ACCEPTANCE_NOT_PASSED","raw_to_parameter_lineage":"PROVIDER_RESPONSE_SHA256_CAPTURED_FOR_SUCCESSFUL_MULTI_PROVIDER_RESPONSES; ENGINE_PARAMETER_FEATURE_DERIVATION_AND_CONSUMPTION_NOT_QUALIFIED","provider_response_integrity":"SUCCESSFUL_API_FOOTBALL_PITCHAPI_AND_STATSBOMB_RESPONSES_SHA256_HASHED; NONEMPTY_ERRORS_ENVELOPES_REJECTED_EVEN_ON_HTTP_200",
            "history_recovery_order":"INDEPENDENT_API_FOOTBALL_WINDOWS_THEN_OPENLIGADB_IF_EXPLICIT_SHORTCUT_THEN_OPEN_MATCHDAY_FINAL_IF_EXPLICIT_REGISTERED_LEAGUE_CODE_OR_FOLDER; NO_FUZZY_COMPETITION_MATCHING",
            "history_reconstruction_fallback":"AMD284_IMPLEMENTED_AMD285_ORDERED_AS_FINAL_RESULTS_ONLY_STAGE; NOT_BOUND_TO_FOUR_ENGINES",
            "professional_evidence_brain":"AMD293_294_ACQUISITION_PLUS_AMD297_299_AUTOMATIC_TACTICAL_DIAGNOSTICS_AND_AMD283_ISOLATED_LAST_RESORT_RECOVERY; FOUR_WINDOWS; NO_WINDOW_BLENDING; FOUR_ENGINE_NUMERIC_CONSUMPTION_NOT_YET_QUALIFIED","deployment":"NOT_PROVEN_BY_LOCAL_HEALTH","amd303_xg_training":"TRAINER_AND_RUNTIME_REGISTRY_APPLIER_REGISTERED; REAL_PROVIDER_HISTORICAL_DATA_NOT_AUTOMATICALLY_ACQUIRED; LIVE_ROUTE_CONSUMPTION_NOT_ENABLED",
            "amd305_historical_xg_collector":"REGISTERED; FREE_KEYLESS_STATSBOMB_OPEN_DATA; SEPARATE_RUN1_AND_RUN2L_REACQUISITION; DATE_ONLY_CUTOFF; PUBLICATION_TIME_UNKNOWN; NOT_CONNECTED_TO_AMD306_ENGINE_CONSUMPTION",
            "amd303_draw_calibration":"INDEPENDENT_CHRONOLOGICAL_TRAINER_REGISTERED; REAL_EVENT_HOLDOUT_NOT_YET_AVAILABLE",
            "amd303_forecast_archive":"POSTGRESQL_APPEND_ONLY_ARCHIVE_REGISTERED; REQUIRES_DATABASE_URL_AND_EXTERNAL_RESTART_VERIFICATION",
            "calibration":"NOT_ESTABLISHED",
            "amd330_scientific_fusion_center":"CORE_IMPLEMENTED_AND_CONNECTED_TO_ENGINE_BOUNDARY; CHRONOLOGICAL_OOF_CALIBRATION_AND_LATER_HOLDOUT_REQUIRED; NO_AUTHENTICATED_REAL_CALIBRATION_CORPUS; RELEASE_NOT_AUTHORIZED",
            "amd331_sequential_lifecycle":"COMBINED_FOUR_WINDOW_ROUTE_DISABLED; RUN1_ACQUISITION_AND_SINGLE_RUN_FOUR_ENGINE_EXECUTION_CONNECTED_TO_DURABLE_POSTGRES_STATE; RUN1_FREEZE_REQUIRES_CHRONOLOGICAL_CALIBRATION_AND_TRUSTED_HMAC; RUN2L_REQUIRES_SERVER_COMMITTED_FREEZE_AND_POSTMORTEM; AUTOMATIC_RAW_EVIDENCE_FEATURE_BUILDER_NOT_CONNECTED",
            "amd331_lifecycle_database":"CONFIGURED" if (os.getenv("CONTRACT58321_LIFECYCLE_DATABASE_URL") or os.getenv("CONTRACT58321_ARCHIVE_DATABASE_URL") or os.getenv("DATABASE_URL")) else "BLOCKED_DATABASE_URL_MISSING",
            "fail_closed":True}

@app.get("/panel", response_class=HTMLResponse)
def mobile_panel():
    """Serve the same-origin, mobile-friendly MCP console; credentials are entered client-side only."""
    panel = Path(__file__).with_name("mobile_panel.html")
    if not panel.is_file():
        return HTMLResponse("<h1>Mobile panel asset is missing</h1>", status_code=503)
    return HTMLResponse(panel.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})


@app.get("/health")
def health(): return _health()

@app.post("/mcp")
async def mcp(request: Request):
    auth_error = _authorize_mcp(request)
    if auth_error is not None:
        return auth_error
    try:
        raw_body = await request.body()
        if len(raw_body) > MAX_MCP_BODY_BYTES:
            return JSONResponse({"error": "Request body too large"}, status_code=413)
        msg = json.loads(raw_body)
    except Exception:
        return JSONResponse({"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Parse error"}},status_code=400)
    if not isinstance(msg,dict) or msg.get("jsonrpc")!="2.0" or "method" not in msg:
        return JSONResponse({"jsonrpc":"2.0","id":msg.get("id") if isinstance(msg,dict) else None,"error":{"code":-32600,"message":"Invalid Request"}},status_code=400)
    mid=msg.get("id"); method=msg["method"]; params=msg.get("params") or {}
    if method.startswith("notifications/"):
        # MCP Streamable HTTP requires an empty 202 response for notifications.
        return Response(status_code=202)
    try:
        if method=="initialize":
            result={"protocolVersion":params.get("protocolVersion","2025-03-26"),"capabilities":{"tools":{"listChanged":False}},"serverInfo":{"name":"contract58321","version":APP_VERSION}}
        elif method=="ping": result={}
        elif method=="tools/list": result={"tools":TOOLS}
        elif method=="tools/call":
            name=params.get("name"); args=params.get("arguments") or {}
            if name=="contract58321_health": payload=_health()
            elif name=="contract58321_collect_historical_xg":
                payload=collect_historical_xg_windows(
                    home_team_name=args["home_team_name"], away_team_name=args["away_team_name"],
                    kickoff_utc=args["kickoff_utc"], competition_name=args["competition_name"],
                    season_name=args["season_name"], max_matches=int(args.get("max_matches",10)),
                    timeout_seconds=float(args.get("timeout_seconds",20)))
            elif name=="contract58321_train_xg_coefficients":
                rows=build_xg_training_rows(args["matches"],max_history=int(args.get("max_history",10)))
                payload=train_xg_both(rows,kickoff_utc=args["kickoff_utc"],ridge=float(args.get("ridge",10.0)))
                payload["feature_build_status"]="EXECUTED_PAST_ONLY_SOURCE_GATED_FEATURES"
                payload["source_acquisition"]="CALLER_SUPPLIED_REAL_PROVIDER_ROWS; NO_AUTOMATIC_HISTORICAL_XG_CRAWLER"
            elif name=="contract58321_apply_xg_registry":
                payload=predict_xg_rates(args["registry"],args["run_id"],args["home_features"],args["away_features"])
            elif name=="contract58321_train_draw_calibration":
                payload=train_draw_both({"RUN1":args["run1_rows"],"RUN2L":args["run2l_rows"]},kickoff_utc=args["kickoff_utc"])
            elif name=="contract58321_archive_forecast":
                payload=archive_write_forecast(args["forecast_id"],args["fixture"],args["run1"],args["run2l"],args["manifest"])
            elif name=="contract58321_archive_settlement":
                payload=archive_settle_forecast(args["forecast_id"],args["home_goals"],args["away_goals"])
            elif name=="contract58321_archive_durability_probe":
                payload=archive_durability_probe()
            elif name=="contract58321_execute_match":
                raise ValueError("Forecast execution is locked: direct caller-supplied engine payloads bypass the required native sequential acquisition, freeze, postmortem, and independent Run2-L lifecycle.")
            elif name=="contract58321_discover_and_acquire_match":
                discovery = discover_fixture_by_names(
                    args["home_team_name"], args["away_team_name"],
                    timezone_name=args.get("timezone_name", "Europe/Amsterdam"),
                    days_ahead=int(args.get("days_ahead", 45)),
                    timeout_seconds=float(args.get("timeout_seconds", 15)))
                if discovery.get("status") != "FIXTURE_DISCOVERED":
                    payload = {
                        "status": discovery.get("status", "UNKNOWN"),
                        "fixture_discovery": discovery,
                        "run1_acquisition": "NOT_STARTED",
                        "run2l_acquisition": "BLOCKED_UNTIL_SERVER_AUTHENTICATED_RUN1_FREEZE_AND_POSTMORTEM",
                        "four_engine_execution": "NOT_EXECUTED",
                        "scientific_fusion": "NOT_EXECUTED",
                        "prediction_release": "BLOCKED_NO_UNIQUE_VERIFIED_FIXTURE",
                    }
                else:
                    # Do not acquire both windows here. The old combined helper
                    # fetched Run1 and Run2-L before Run1 freeze/postmortem.
                    # Discovery is safe; sequential acquisition must use the
                    # dedicated lifecycle endpoint until the server coordinator
                    # and authenticated state store are complete.
                    payload = {
                        "status": "FIXTURE_DISCOVERED_SEQUENTIAL_LIFECYCLE_REQUIRED",
                        "fixture_discovery": discovery,
                        "run1_next_step": "CALL_contract58321_acquire_independent_run_WITH_RUN1",
                        "run2l_acquisition": "BLOCKED_UNTIL_SERVER_AUTHENTICATED_RUN1_FREEZE_AND_POSTMORTEM",
                        "four_engine_execution": "NOT_EXECUTED",
                        "scientific_fusion": "NOT_EXECUTED",
                        "prediction_release": "BLOCKED",
                        "reason": "combined four-window acquisition is disabled because it violates Run1-freeze-before-Run2-L ordering",
                    }
                result = {"content":[{"type":"text","text":json.dumps(payload,ensure_ascii=False,allow_nan=False)}],
                          "structuredContent":payload,"isError":False}
                return JSONResponse({"jsonrpc":"2.0","id":mid,"result":result}) if mid is not None else Response(status_code=202)

                # ZERO-DELETION RETENTION: former combined acquisition body is
                # preserved below for audit/history only. It is unreachable because
                # the sequential-order guard above returns before this legacy body.
                # Never reactivate it; it fetched Run1 and Run2-L before Run1 freeze.
                discovery = discover_fixture_by_names(
                    args["home_team_name"], args["away_team_name"],
                    timezone_name=args.get("timezone_name", "Europe/Amsterdam"),
                    days_ahead=int(args.get("days_ahead", 45)),
                    timeout_seconds=float(args.get("timeout_seconds", 15)))
                if discovery.get("status") != "FIXTURE_DISCOVERED":
                    payload = {
                        "status": discovery.get("status", "UNKNOWN"),
                        "fixture_discovery": discovery,
                        "four_engine_execution": "NOT_EXECUTED",
                        "prediction_release": "BLOCKED_NO_UNIQUE_VERIFIED_FIXTURE",
                    }
                else:
                    fixture = discovery["fixture"]
                    season = int((fixture.get("competition") or {}).get("season")
                                 or fixture["kickoff_utc"][:4])
                    history = _safe_professional_acquisition(
                        fixture={
                            "fixture_id": str(fixture["fixture_id"]),
                            "kickoff_utc": fixture["kickoff_utc"],
                            "home_team_id": int(fixture["home"]["id"]),
                            "away_team_id": int(fixture["away"]["id"]),
                            "home_team_name": args["home_team_name"],
                            "away_team_name": args["away_team_name"],
                            "league_shortcut": args.get("league_shortcut"),
                            "season": season,
                        },
                        season=season,
                        timeout_seconds=float(args.get("timeout_seconds", 20)))
                    recovery = _attach_acquired_evidence_diagnostics(
                        history,
                        home_team_id=int(fixture["home"]["id"]),
                        away_team_id=int(fixture["away"]["id"]),
                        kickoff_utc=fixture["kickoff_utc"],
                        timezone_name=args.get("timezone_name", "Europe/Amsterdam"),
                        timeout_seconds=float(args.get("timeout_seconds", 15)))
                    history_target_met = recovery["professional_target_met"]
                    legacy_history_target_met = recovery["legacy_target_met"]
                    legacy_history_fallback = recovery["legacy_independent_history_fallback"]
                    legacy_history_error = recovery["legacy_independent_history_error"]
                    automated_tactical_diagnostics = recovery["automated_tactical_diagnostics"]
                    history_window_selection = recovery["history_window_selection"]
                    acquisition = _safe_multi_provider_acquisition(
                        api_football_fixture_id=int(fixture["fixture_id"]),
                        home_team_id=int(fixture["home"]["id"]),
                        away_team_id=int(fixture["away"]["id"]),
                        season=season,
                        timeout_seconds=float(args.get("timeout_seconds", 15)),
                        api_football_enabled=not history.get("api_football_rate_limit_detected", False))
                    # AMD285: attempt sources in order. Open-Matchday reconstruction is
                    # last and is skipped when an earlier source already supplies all four
                    # five-match windows. OpenLigaDB is a results-only alternative, not a
                    # substitute for event/lineup evidence.
                    embedded_fallback = history.get("fallback")
                    if (history_target_met and isinstance(embedded_fallback, dict)
                            and embedded_fallback.get("status") in {"EXECUTED", "EXECUTED_PARTIAL", "EXECUTED_CACHED_NOT_INDEPENDENT"}):
                        openligadb_fallback = embedded_fallback
                    elif history_target_met:
                        openligadb_fallback = {"status": "NOT_NEEDED_PRIMARY_HISTORY_TARGET_MET"}
                    else:
                        openligadb_fallback = embedded_fallback
                    if not history_target_met and not openligadb_fallback:
                        league_shortcut = args.get("league_shortcut")
                        season_number = (fixture.get("competition") or {}).get("season")
                        if isinstance(season_number, bool) or not isinstance(season_number, int):
                            season_number = None
                        if league_shortcut and season_number and season_number >= 2000:
                            try:
                                openligadb_fallback = build_openligadb_features(
                                    args["home_team_name"], args["away_team_name"],
                                    league_shortcut, season_number, fixture["kickoff_utc"])
                            except (OpenLigaDBError, ValueError, TimeoutError) as exc:
                                openligadb_fallback = {
                                    "status": "UNAVAILABLE_OR_IDENTITY_UNRESOLVED",
                                    "reason": str(exc),
                                    "provider": "OpenLigaDB",
                                }
                        else:
                            openligadb_fallback = {
                                "status": "NOT_REQUESTED_REQUIRED_LEAGUE_SHORTCUT_OR_VERIFIED_SEASON_MISSING",
                                "provider": "OpenLigaDB",
                            }
                    openligadb_windows = (openligadb_fallback or {}).get("windows") or {}
                    openligadb_target_met = (
                        (openligadb_fallback or {}).get("sample_quality", {}).get("status") == "TARGET_MET"
                        or (
                            (openligadb_fallback or {}).get("status") in {"EXECUTED", "EXECUTED_PARTIAL"}
                            and all(isinstance(openligadb_windows.get(k), dict)
                                    and openligadb_windows[k].get("sample_count", 0) >= 5
                                    for k in ("run1_home_all_venue", "run1_away_all_venue",
                                              "run2l_home_home", "run2l_away_away"))
                        )
                    )
                    reconstruction = None
                    fallback_target = _resolve_final_reconstruction_target(args, fixture)
                    fallback_resolution = fallback_target["resolution"]
                    competition_folder = fallback_target["competition_folder"]
                    season_code = fallback_target["season_code"]
                    if history_target_met:
                        reconstruction = {"status": "NOT_NEEDED_PRIMARY_HISTORY_TARGET_MET"}
                    elif openligadb_target_met:
                        reconstruction = {"status": "NOT_NEEDED_OPENLIGADB_TARGET_MET"}
                    elif competition_folder and season_code:
                        reconstruction = reconstruct_history_from_open_matchday(
                            competition_folder=competition_folder,
                            season_code=season_code,
                            home_team_name=args["home_team_name"],
                            away_team_name=args["away_team_name"],
                            kickoff_utc=fixture["kickoff_utc"],
                            home_team_id=int(fixture["home"]["id"]),
                            away_team_id=int(fixture["away"]["id"]),
                            timeout_seconds=float(args.get("timeout_seconds", 20)))
                    elif fallback_resolution and fallback_resolution.get("status") == "NOT_COVERED_BY_PROVIDER":
                        reconstruction = {
                            "status": "FINAL_FALLBACK_PROVIDER_COVERAGE_GAP",
                            "resolution": fallback_resolution,
                            "reconstruction": "NOT_POSSIBLE_FROM_THIS_PROVIDER; retain other source evidence and explicit UNKNOWNs",
                        }
                    else:
                        reconstruction = {
                            "status": "FINAL_FALLBACK_NOT_RUN_EXPLICIT_COMPETITION_MAPPING_REQUIRED",
                            "resolution": fallback_resolution,
                            "required_input": "competition_folder or registered league_code",
                            "season_code": season_code or "NOT_AVAILABLE_FROM_VERIFIED_FIXTURE_METADATA",
                        }
                    payload = {
                        "status": "FIXTURE_DISCOVERED_EVIDENCE_ACQUISITION_RETURNED",
                        "fixture_discovery": discovery,
                        "independent_recent_history": history,
                        "professional_evidence_brain": history.get("features"),
                        "legacy_independent_history_fallback": legacy_history_fallback,
                        "legacy_independent_history_error": legacy_history_error,
                        "history_window_selection": history_window_selection,
                        "automated_tactical_diagnostics": automated_tactical_diagnostics,
                        "openligadb_results_fallback": openligadb_fallback,
                        "historical_reconstruction_fallback": reconstruction,
                        "historical_reconstruction_resolution": fallback_resolution or {
                            "status": "DIRECT_FOLDER_ACCEPTED" if competition_folder else "EXPLICIT_MAPPING_NOT_SUPPLIED",
                            "competition_folder": competition_folder},
                        "match_evidence": acquisition,
                        "four_engine_execution": "NOT_EXECUTED_AUTOMATED_FEATURE_TO_ENGINE_INPUT_BUILDER_NOT_YET_QUALIFIED",
                        "t_minus_10_capture": "NOT_CAPTURED",
                        "draw_calibration": "NOT_VALIDATED",
                        "double_chance": "BLOCKED_NOT_CALIBRATED",
                        "prediction_release": "BLOCKED_UNTIL_INDEPENDENT_RUN_PACKAGES_AND_ALL_ENGINE_INPUTS_ARE_VALIDATED",
                    }

            elif name=="contract58321_acquire_independent_run":
                fixture=args["fixture"]
                run_label=args["run_label"]
                fixture_id=str(fixture.get("fixture_id",""))
                if not fixture_id:
                    raise ValueError("fixture.fixture_id is required for durable lifecycle state")
                state=lifecycle_load_state(fixture_id)
                if run_label=="RUN1":
                    if state is not None:
                        raise LifecycleStoreError("RUN1 acquisition already exists for this fixture; immutable lifecycle replay blocked")
                    payload=acquire_one_run(
                        fixture=fixture, run_label="RUN1", season=args.get("season"),
                        timeout_seconds=float(args.get("timeout_seconds",20)))
                    if payload.get("acquisition",{}).get("sample_target_met") is True:
                        lifecycle_commit_stage(fixture_id,"RUN1_ACQUIRED",{"acquisition":payload["acquisition"]})
                    else:
                        payload["durable_lifecycle_status"]="NOT_COMMITTED_INCOMPLETE_SAMPLE"
                elif run_label=="RUN2L":
                    if not state or state.get("stage")!="RUN1_POSTMORTEM_COMMITTED":
                        raise LifecycleStoreError("RUN2L blocked until server-persisted Run1 execution, calibrated freeze and postmortem are committed")
                    acquisition=acquire_professional_evidence_run(
                        fixture=fixture,run_label="RUN2L",season=args.get("season"),
                        timeout_seconds=float(args.get("timeout_seconds",20)))
                    payload={
                        "status":"ONE_RUN_ACQUISITION_COMPLETED" if acquisition.get("sample_target_met") else "ONE_RUN_ACQUISITION_PARTIAL",
                        "run_label":"RUN2L","fixture":fixture,"acquisition":acquisition,
                        "four_engine_execution":"NOT_EXECUTED","scientific_fusion":"NOT_EXECUTED",
                        "prediction_release":"BLOCKED",
                    }
                    if acquisition.get("sample_target_met") is True:
                        lifecycle_commit_stage(fixture_id,"RUN2L_ACQUIRED",{"acquisition":acquisition})
                    else:
                        payload["durable_lifecycle_status"]="NOT_COMMITTED_INCOMPLETE_SAMPLE"
                else:
                    raise ValueError("run_label must be RUN1 or RUN2L")
            elif name=="contract58321_execute_staged_engine_run":
                fixture_id=args["fixture_id"]
                run_label=args["run_label"]
                state=lifecycle_load_state(fixture_id)
                expected_stage="RUN1_ACQUIRED" if run_label=="RUN1" else "RUN2L_ACQUIRED"
                if not state or state.get("stage")!=expected_stage:
                    raise LifecycleStoreError(f"{run_label} execution requires persisted stage {expected_stage}")
                manifest=args["evidence_manifest"]
                stored_key="run1_acquisition" if run_label=="RUN1" else "run2l_acquisition"
                stored_acq=state["state"].get(stored_key) or {}
                supplied_acq=(manifest.get("acquisition") or {}).get("acquisition_id")
                if supplied_acq!=stored_acq.get("acquisition_id"):
                    raise LifecycleStoreError("engine evidence manifest is not bound to the server-persisted acquisition_id")
                supplied_windows=(manifest.get("acquisition") or {}).get("windows") or {}
                stored_windows=stored_acq.get("windows") or {}
                expected_windows=({"run1_home_all_venue","run1_away_all_venue"} if run_label=="RUN1"
                                  else {"run2l_home_home","run2l_away_away"})
                if set(supplied_windows)!=expected_windows or set(stored_windows)!=expected_windows:
                    raise LifecycleStoreError("engine manifest does not contain the exact two persisted acquisition windows")
                for window_name in expected_windows:
                    if _lifecycle_canonical_hash(supplied_windows[window_name]) != _lifecycle_canonical_hash(stored_windows[window_name]):
                        raise LifecycleStoreError(f"engine manifest window {window_name} differs from server-persisted raw acquisition")
                if manifest.get("fixture",{}).get("fixture_id") not in (None,fixture_id):
                    raise LifecycleStoreError("evidence manifest fixture identity does not match lifecycle fixture_id")
                native=_run_config(args["native_config"])
                pathway=_run_config(args["pathway_config"])
                signals=[_pathway_signal(x) for x in args["pathway_signals"]]
                event=_event_model(args["event_model"])
                stateful=_match_config(args["stateful_config"])
                run1_selected=(state["state"].get("run1_freeze") or {}).get("selected_class") if run_label=="RUN2L" else None
                payload=execute_single_run(
                    run_label=run_label,evidence_manifest=manifest,
                    native_config=native,pathway_config=pathway,pathway_signals=signals,
                    event_model=event,stateful_config=stateful,
                    run1_selected_class=run1_selected)
                payload["feature_builder_status"]="CALLER_TYPED_INPUTS_NOT_SERVER_BUILT"
                lifecycle_commit_stage(
                    fixture_id,"RUN1_EXECUTED" if run_label=="RUN1" else "RUN2L_EXECUTED",
                    {"execution":payload})
                payload["durable_lifecycle_status"]="EXECUTION_COMMITTED_TO_POSTGRESQL"
                payload["feature_builder_status"]="CALLER_TYPED_INPUTS; AUTOMATIC_RAW_EVIDENCE_BUILDER_NOT_YET_CONNECTED"
                payload["prediction_release"]="BLOCKED"
            elif name=="contract58321_freeze_run1":
                fixture_id=args["fixture_id"]
                state=lifecycle_load_state(fixture_id)
                if not state or state.get("stage")!="RUN1_EXECUTED":
                    raise LifecycleStoreError("Run1 freeze requires a persisted RUN1_EXECUTED state")
                execution=state["state"].get("run1_execution") or {}
                if execution.get("feature_builder_status")!="SERVER_BUILT_FROM_PERSISTED_ACQUISITION":
                    raise LifecycleStoreError("Run1 freeze blocked: automatic server-side raw-evidence feature builder has not qualified")
                engine_outputs=execution.get("engine_probability_outputs") or {}
                fused=fuse_run1_decision(
                    engine_outputs=engine_outputs,
                    calibration_artifact=args["calibration_artifact"],
                    current_engine_sha256=_current_engine_source_sha256())
                artifact=args["calibration_artifact"]
                freeze={
                    "fixture_id":fixture_id,
                    "scientific_fusion_status":"CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED",
                    "selected_class":fused["selected"],
                    "execution_sha256":_lifecycle_canonical_hash(execution),
                    "calibration_artifact_sha256":artifact.get("artifact_sha256"),
                    "calibration_corpus_sha256":artifact.get("corpus_sha256"),
                    "server_attestation_hmac":args["server_attestation_hmac"],
                }
                committed=lifecycle_commit_stage(fixture_id,"RUN1_FROZEN",{"freeze":freeze})
                payload={"status":"RUN1_FROZEN_AND_SERVER_ATTESTED","run1_decision":fused,
                         "freeze":freeze,"lifecycle_commit":committed,
                         "next_step":"COMMIT_COMPLETE_RUN1_POSTMORTEM"}
            elif name=="contract58321_commit_run1_postmortem":
                fixture_id=args["fixture_id"]
                state=lifecycle_load_state(fixture_id)
                if not state or state.get("stage")!="RUN1_FROZEN":
                    raise LifecycleStoreError("Run1 postmortem requires a persisted signed Run1 freeze")
                committed=lifecycle_commit_stage(
                    fixture_id,"RUN1_POSTMORTEM_COMMITTED",
                    {"postmortem":args["postmortem"]})
                payload={"status":"RUN1_POSTMORTEM_DURABLY_COMMITTED",
                         "lifecycle_commit":committed,
                         "next_step":"RUN2L_ACQUISITION_ALLOWED"}
            elif name=="contract58321_lifecycle_status":
                fixture_id=args["fixture_id"]
                state=lifecycle_load_state(fixture_id)
                from contract58321_lifecycle_store import history as lifecycle_history
                payload={"fixture_id":fixture_id,"state":state,
                         "history":lifecycle_history(fixture_id),
                         "release_authorized":bool(state and state.get("stage")=="RELEASED")}
            elif name=="contract58321_acquire_professional_evidence":
                payload=_safe_professional_acquisition(
                    fixture={key: args.get(key) for key in (
                        "fixture_id","kickoff_utc","home_team_id","away_team_id",
                        "home_team_name","away_team_name","league_shortcut","season")},
                    season=args.get("season"),
                    timeout_seconds=float(args.get("timeout_seconds",20)))
                if isinstance(args.get("home_team_id"), int) and isinstance(args.get("away_team_id"), int):
                    recovery = _attach_acquired_evidence_diagnostics(
                        payload, home_team_id=args["home_team_id"],
                        away_team_id=args["away_team_id"], kickoff_utc=args["kickoff_utc"],
                        timezone_name=args.get("timezone_name", "Europe/Amsterdam"),
                        timeout_seconds=float(args.get("timeout_seconds",15)))
                    payload.update({
                        "legacy_independent_history_fallback": recovery["legacy_independent_history_fallback"],
                        "legacy_independent_history_error": recovery["legacy_independent_history_error"],
                        "history_window_selection": recovery["history_window_selection"],
                        "automated_tactical_diagnostics": recovery["automated_tactical_diagnostics"],
                    })
                else:
                    payload["automated_tactical_diagnostics"] = _build_acquired_tactical_diagnostics(payload)
            elif name=="contract58321_build_dual_run_draw_state_configs": payload=build_dual_run_draw_configs(**args)
            elif name=="contract58321_execute_analyst_packages":
                raise ValueError("Forecast execution is locked: analyst-supplied packages are not an authorized sequential native acquisition route.")
            elif name=="contract58321_acquire_team_form": payload=acquire_run2l_samples(args["home_team_id"],args["away_team_id"],args["kickoff_utc"])
            elif name=="contract58321_acquire_openligadb_league": payload=fetch_league_matches(args["league_shortcut"],args["season"])
            elif name=="contract58321_build_free_match_features":
                payload=build_openligadb_features(args["home_team_name"],args["away_team_name"],args["league_shortcut"],int(args["season"]),args["kickoff_utc"])
            elif name=="contract58321_acquire_open_matchday_features":
                folder = args.get("competition_folder")
                resolution = None
                if not folder:
                    resolution = resolve_open_matchday_folder(args.get("league_code", ""))
                    folder = resolution.get("competition_folder")
                if not folder:
                    payload = resolution or {"status": "UNKNOWN_LEAGUE_CODE"}
                else:
                    payload=acquire_open_matchday_features(
                        competition_folder=folder,
                        season_code=args["season_code"],
                        home_team=args["home_team"], away_team=args["away_team"],
                        kickoff_utc=args["kickoff_utc"],
                        timeout_seconds=float(args.get("timeout_seconds",20)))
                    payload["competition_resolution"] = resolution or {
                        "status": "DIRECT_FOLDER_ACCEPTED", "competition_folder": folder}
            elif name=="contract58321_acquire_multi_provider_match_evidence":
                payload=acquire_multi_provider_match_evidence(
                    api_football_fixture_id=int(args["api_football_fixture_id"]),
                    home_team_id=int(args["home_team_id"]), away_team_id=int(args["away_team_id"]),
                    season=int(args["season"]), pitchapi_match_id=args.get("pitchapi_match_id"),
                    statsbomb_competition_id=args.get("statsbomb_competition_id"),
                    statsbomb_season_id=args.get("statsbomb_season_id"),
                    statsbomb_match_id=args.get("statsbomb_match_id"),
                    timeout_seconds=float(args.get("timeout_seconds",15)))
            elif name=="contract58321_analyze_run2l_behavior":
                payload=build_run2l_behavior_features(
                    args["home_team_home"], args["away_team_away"])
            elif name=="contract58321_build_dual_run_tactical_features":
                run1 = build_tactical_features("RUN1", args["run1_samples"])
                run2l = build_tactical_features("RUN2L", args["run2l_samples"])
                payload = {
                    "status": "BOTH_RUNS_TACTICAL_ANALYSIS_EXECUTED",
                    "run1": run1, "run2l": run2l,
                    "forecast_effect_status": "DESCRIPTIVE_ONLY_UNTIL_CHRONOLOGICAL_COEFFICIENTS_ARE_VALIDATED_AND_CONSUMED",
                    "warning": "Numeric features and matchup interactions are derived, but this tool does not execute or modify the four prediction engines."
                }
            elif name=="contract58321_execute_amd257_by_team_names":
                raise ValueError("Forecast execution is locked: AMD257 results-only execution is not the mandatory four-engine sequential release pipeline.")
            elif name=="contract58321_execute_amd257_prediction":
                raise ValueError("Forecast execution is locked: AMD257 results-only execution is not the mandatory four-engine sequential release pipeline.")
            else: return JSONResponse({"jsonrpc":"2.0","id":mid,"error":{"code":-32602,"message":"Unknown tool"}})
            result={"content":[{"type":"text","text":json.dumps(payload,ensure_ascii=False,allow_nan=False)}],"structuredContent":payload,"isError":False}
        else:
            return JSONResponse({"jsonrpc":"2.0","id":mid,"error":{"code":-32601,"message":f"Method not found: {method}"}})
        return JSONResponse({"jsonrpc":"2.0","id":mid,"result":result}) if mid is not None else Response(status_code=202)
    except Exception as exc:
        # Do not leak stack traces or credentials through MCP.
        code=-32000
        # Do not echo arbitrary exception text from providers or payloads.
        safe_message = "Request rejected or execution failed; inspect server-side diagnostics."
        if isinstance(exc, (ValueError, EvidenceGateError)):
            safe_message = str(exc)[:500]
        return JSONResponse({"jsonrpc":"2.0","id":mid,"error":{"code":code,"message":safe_message,"data":{"type":type(exc).__name__}}})

if __name__=="__main__":
    import uvicorn
    uvicorn.run("contract58321_mcp_server:app",host="0.0.0.0",port=int(os.getenv("PORT","8000")))