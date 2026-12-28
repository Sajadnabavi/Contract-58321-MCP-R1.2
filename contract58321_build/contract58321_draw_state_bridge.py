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
        for record in registry:
            artifact_id = str(record.get("validation_artifact_id", "")).strip()
            artifact_hash = str(record.get("validation_artifact_sha256", "")).strip()
            artifact = calibration_ledger.get(artifact_id)
            if (not artifact or not artifact_hash or artifact.get("payload_sha256") != artifact_hash
                    or artifact.get("run_id") != run_id
                    or not artifact.get("immutable") is True):
                raise DrawStateError(f"{run_id} coefficient lacks a matching immutable holdout artifact in the evidence manifest")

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
