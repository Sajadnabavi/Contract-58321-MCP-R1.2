"""AMD288: provenance-checked bridge from AMD270 event features to stateful MC configs.

This adapter does not acquire or invent event timelines or calibration coefficients.
It accepts only complete source-linked timelines and two independent, validated
chronological coefficient registries. It returns configs only when every gate passes.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from typing import Any, Mapping, Sequence

from contract58321_draw_state import (
    DrawStateError,
    build_draw_state_package,
    build_stateful_match_config,
)


def _fingerprint(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def _utc(value: Any):
    if not isinstance(value, str):
        raise DrawStateError("calibration timestamp must be ISO-8601")
    try:
        from datetime import datetime, timezone
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DrawStateError("invalid calibration timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise DrawStateError("calibration timestamp must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _verify_calibration_artifact(artifact: Mapping[str, Any], run_id: str,
                                 registry: Sequence[Mapping[str, Any]],
                                 kickoff_utc: str) -> None:
    """Recompute draw Brier/LogLoss from immutable, row-level chronological holdout data."""
    payload = artifact.get("payload")
    if not isinstance(payload, Mapping):
        raise DrawStateError(f"{run_id} calibration artifact must include its actual holdout payload")
    digest = _fingerprint(payload)
    if artifact.get("payload_sha256") != digest:
        raise DrawStateError(f"{run_id} calibration artifact payload SHA-256 mismatch")
    if artifact.get("immutable") is not True or payload.get("schema") != "AMD288_DRAW_CALIBRATION_HOLDOUT_V1":
        raise DrawStateError(f"{run_id} calibration artifact is not a frozen AMD288 holdout artifact")
    if payload.get("run_id") != run_id:
        raise DrawStateError(f"{run_id} calibration artifact run identity mismatch")
    if not payload.get("validation_id"):
        raise DrawStateError(f"{run_id} calibration artifact requires a validation identity")
    training_end = _utc(payload.get("training_end_utc"))
    holdout_start = _utc(payload.get("holdout_start_utc"))
    holdout_end = _utc(payload.get("holdout_end_utc"))
    kickoff = _utc(kickoff_utc)
    if not training_end < holdout_start <= holdout_end < kickoff:
        raise DrawStateError(f"{run_id} calibration artifact is not strictly chronological and pre-kickoff")
    rows = payload.get("rows")
    if not isinstance(rows, list) or len(rows) < 100:
        raise DrawStateError(f"{run_id} calibration artifact requires at least 100 actual holdout rows")
    ids, dates, baseline_brier, model_brier, baseline_logloss, model_logloss = set(), [], [], [], [], []
    for row in rows:
        if not isinstance(row, Mapping):
            raise DrawStateError(f"{run_id} holdout row is malformed")
        mid = str(row.get("match_id", "")).strip()
        if not mid or mid in ids:
            raise DrawStateError(f"{run_id} holdout match IDs must be non-empty and unique")
        ids.add(mid)
        when = _utc(row.get("kickoff_utc"))
        if not holdout_start <= when <= holdout_end or when >= kickoff:
            raise DrawStateError(f"{run_id} holdout row lies outside its declared chronological window")
        dates.append(when)
        outcome = row.get("actual_draw")
        if not isinstance(outcome, bool):
            raise DrawStateError(f"{run_id} holdout actual_draw must be boolean")
        probs = (row.get("baseline_probability"), row.get("model_probability"))
        if any(isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p) or not 0 < p < 1 for p in probs):
            raise DrawStateError(f"{run_id} holdout probabilities must be finite and strictly between zero and one")
        target = 1.0 if outcome else 0.0
        for p, brier, logloss in ((float(probs[0]), baseline_brier, baseline_logloss),
                                  (float(probs[1]), model_brier, model_logloss)):
            brier.append((p - target) ** 2)
            logloss.append(-(target * math.log(p) + (1.0-target) * math.log1p(-p)))
    if dates != sorted(dates):
        raise DrawStateError(f"{run_id} holdout rows must be chronological")
    metrics = {
        "baseline_brier": sum(baseline_brier) / len(rows),
        "model_brier": sum(model_brier) / len(rows),
        "baseline_logloss": sum(baseline_logloss) / len(rows),
        "model_logloss": sum(model_logloss) / len(rows),
    }
    if not (metrics["model_brier"] < metrics["baseline_brier"]
            and metrics["model_logloss"] < metrics["baseline_logloss"]):
        raise DrawStateError(f"{run_id} draw model failed recomputed chronological holdout metrics")
    for record in registry:
        if (record.get("validation_id") != payload.get("validation_id")
                or record.get("holdout_n") != len(rows)
                or _utc(record.get("training_end_utc")) != training_end
                or _utc(record.get("holdout_start_utc")) != holdout_start
                or _utc(record.get("holdout_end_utc")) != holdout_end):
            raise DrawStateError(f"{run_id} coefficient chronology/sample does not match its holdout artifact")
        for key, actual in metrics.items():
            supplied = record.get(key)
            if isinstance(supplied, bool) or not isinstance(supplied, (int, float)) or not math.isclose(float(supplied), actual, rel_tol=1e-9, abs_tol=1e-12):
                raise DrawStateError(f"{run_id} coefficient {key} does not match recomputed holdout rows")


def build_dual_run_draw_configs(
    *,
    kickoff_utc: str,
    run1_home: Sequence[Mapping[str, Any]],
    run1_away: Sequence[Mapping[str, Any]],
    run2l_home_home: Sequence[Mapping[str, Any]],
    run2l_away_away: Sequence[Mapping[str, Any]],
    evidence_manifest: Mapping[str, Any],
    run1_registry: Sequence[Mapping[str, Any]] | None,
    run2l_registry: Sequence[Mapping[str, Any]] | None,
    run1_home_lambda: float,
    run1_away_lambda: float,
    run2l_home_lambda: float,
    run2l_away_lambda: float,
    simulations: int = 100000,
) -> dict[str, Any]:
    """Build independent RUN1/RUN2L stateful configs after full lineage checks."""
    if not isinstance(evidence_manifest, Mapping):
        raise DrawStateError("evidence_manifest is required")
    if isinstance(simulations, bool) or not isinstance(simulations, int) or simulations < 1:
        raise DrawStateError("simulations must be a positive integer")
    lambdas = (run1_home_lambda, run1_away_lambda, run2l_home_lambda, run2l_away_lambda)
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in lambdas):
        raise DrawStateError("all four run-specific baseline lambdas must be finite and positive")

    manifest_fixture = evidence_manifest.get("fixture") or {}
    if manifest_fixture.get("kickoff_utc") != kickoff_utc:
        raise DrawStateError("kickoff_utc does not match the evidence manifest fixture")
    source_map = {
        x.get("source_id"): x
        for x in evidence_manifest.get("sources", [])
        if isinstance(x, Mapping) and x.get("source_id")
    }
    record_map = {
        x.get("record_id"): x
        for x in evidence_manifest.get("evidence_records", [])
        if isinstance(x, Mapping) and x.get("record_id")
    }
    if not source_map or not record_map:
        raise DrawStateError("manifest must contain source and evidence-record ledgers")

    package = build_draw_state_package(
        kickoff_utc=kickoff_utc,
        run1_home=run1_home,
        run1_away=run1_away,
        run2l_home_home=run2l_home_home,
        run2l_away_away=run2l_away_away,
    )
    if package.get("status") != "VERIFIED_DERIVED_DESCRIPTIVE":
        raise DrawStateError("both runs require five complete event-derived profiles")

    all_profiles = (
        package["run1"]["home"], package["run1"]["away"],
        package["run2l"]["home"], package["run2l"]["away"],
    )
    for profile, rows in zip(all_profiles, (run1_home, run1_away, run2l_home_home, run2l_away_away)):
        rows_by_id = {str(row.get("match_id")): row for row in rows}
        for source_id in profile["source_ids"]:
            if source_id not in source_map:
                raise DrawStateError(f"event source {source_id} is absent from evidence manifest")
        for record_id in profile["evidence_record_ids"]:
            if record_id not in record_map:
                raise DrawStateError(f"event record {record_id} is absent from evidence manifest")
            record = record_map[record_id]
            match_id = str(record.get("match_id", ""))
            row = rows_by_id.get(match_id)
            if record.get("source_id") not in profile["source_ids"]:
                raise DrawStateError(f"event record {record_id} source does not match its profile")
            if row is None or record.get("source_id") != row.get("source_id"):
                raise DrawStateError(f"event record {record_id} does not bind to its exact match/source")
            source = source_map[record["source_id"]]
            if not row.get("source_url") or source.get("url") != row.get("source_url"):
                raise DrawStateError(f"event match {match_id} source URL does not match the evidence ledger")
        if len(profile["match_ids"]) != 5:
            raise DrawStateError("each profile must contain exactly five distinct matches")

    calibration_ledger = {
        str(x.get("artifact_id")): x
        for x in evidence_manifest.get("calibration_artifacts", [])
        if isinstance(x, Mapping) and x.get("artifact_id")
    }
    if not calibration_ledger:
        raise DrawStateError("manifest must contain a calibration_artifacts ledger with frozen holdout artifacts")
    for run_id, registry in (("RUN1", run1_registry), ("RUN2L", run2l_registry)):
        if not registry:
            raise DrawStateError(f"{run_id} requires its own non-empty chronological coefficient registry")
        artifact_refs = {(str(x.get("validation_artifact_id", "")).strip(),
                          str(x.get("validation_artifact_sha256", "")).strip())
                         for x in registry}
        if len(artifact_refs) != 1 or not next(iter(artifact_refs))[0] or not next(iter(artifact_refs))[1]:
            raise DrawStateError(f"{run_id} coefficients must share exactly one immutable holdout artifact reference")
        for record in registry:
            artifact_id = str(record.get("validation_artifact_id", "")).strip()
            artifact_hash = str(record.get("validation_artifact_sha256", "")).strip()
            artifact = calibration_ledger.get(artifact_id)
            if (not artifact or not artifact_hash or artifact.get("payload_sha256") != artifact_hash
                    or artifact.get("run_id") != run_id
                    or artifact.get("immutable") is not True):
                raise DrawStateError(f"{run_id} coefficient lacks a matching immutable holdout artifact in the evidence manifest")
        _verify_calibration_artifact(
            next((x for x in evidence_manifest.get("calibration_artifacts", [])
                  if isinstance(x, Mapping) and str(x.get("artifact_id")) ==
                  str(registry[0].get("validation_artifact_id", "")).strip()), {}),
            run_id, registry, kickoff_utc,
        )

    configs = {}
    for run_id, registry, home_lam, away_lam, seed in (
        ("RUN1", run1_registry, run1_home_lambda, run1_away_lambda, 58321),
        ("RUN2L", run2l_registry, run2l_home_lambda, run2l_away_lambda, 58322),
    ):
        result = build_stateful_match_config(
            package=package,
            run_id=run_id,
            registry=registry,
            kickoff_utc=kickoff_utc,
            home_lambda90=float(home_lam),
            away_lambda90=float(away_lam),
            seed=seed,
            simulations=simulations,
        )
        if result.get("status") != "EXECUTED_VALIDATED_DRAW_STATE_EFFECTS" or result.get("config") is None:
            raise DrawStateError(f"{run_id} draw registry did not pass all six validated state consumers")
        configs[run_id] = {
            "config": {
                "home_lambda90": result["config"].home_lambda90,
                "away_lambda90": result["config"].away_lambda90,
                "seed": result["config"].seed,
                "simulations": result["config"].simulations,
                "max_minute": result["config"].max_minute,
                "effects": [],
                "interventions": [],
                "state_effects": {
                    key: list(value) for key, value in result["config"].state_effects.items()
                },
                "state_effects_source_ids": {
                    key: list(value) for key, value in result["config"].state_effects_source_ids.items()
                },
            },
            "status": result["status"],
            "numeric_consumer": result["numeric_consumer"],
            "numeric_effect_applied": result["numeric_effect_applied"],
            "validated_parameters": sorted(result["consumed_state_effects"]),
            "registry_fingerprint": _fingerprint(list(registry or [])),
        }

    run1_ids = sorted(set(package["run1"]["home"]["match_ids"]) | set(package["run1"]["away"]["match_ids"]))
    run2_ids = sorted(set(package["run2l"]["home"]["match_ids"]) | set(package["run2l"]["away"]["match_ids"]))
    independence = {
        "team_feature_packages_separate": True,
        "run1_match_ids": run1_ids,
        "run2l_match_ids": run2_ids,
        "overlap_between_run1_and_run2l_match_ids": sorted(set(run1_ids) & set(run2_ids)),
        "run2l_venue_scopes_verified": {
            "home": package["run2l"]["home"]["venue_scope"] == "home",
            "away": package["run2l"]["away"]["venue_scope"] == "away",
        },
    }
    if not all(independence["run2l_venue_scopes_verified"].values()):
        raise DrawStateError("RUN2-L event feature package contains mixed venue scopes")
    return {
        "module": "AMD288_DUAL_RUN_DRAW_STATE_ENGINE_BRIDGE",
        "status": "BOTH_RUNS_DRAW_STATE_CONFIGS_BUILT_AND_LINEAGE_VALIDATED",
        "run1": configs["RUN1"],
        "run2l": configs["RUN2L"],
        "draw_feature_package_fingerprint": _fingerprint(package),
        "evidence_manifest_fingerprint": _fingerprint(evidence_manifest),
        "calibration_artifact_ids": sorted(calibration_ledger),
        "independence_audit": independence,
        "numeric_consumer": "contract58321_stateful.MatchConfig.state_effects",
        "probability_override": False,
        "release_note": "This bridge does not authorize final 1X2 or Double Chance release; the full four-engine and chronological calibration gates remain mandatory.",
    }
