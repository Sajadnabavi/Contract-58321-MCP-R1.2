"""AMD273 MCP adapter: one-run-at-a-time native history acquisition.

This module deliberately does not claim orchestration, engine execution, T-10,
calibration, or forecast-release authority. It exposes the existing AMD337
single-run provider adapter through a strict MCP-facing contract.
"""
from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Mapping

from contract58321_evidence_acquisition import acquire_professional_evidence_run


class LifecycleRequestError(ValueError):
    pass


def canonical_sha256(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")
    return sha256(raw).hexdigest()


def _validate_fixture(fixture: Mapping[str, Any]) -> dict:
    if not isinstance(fixture, Mapping):
        raise LifecycleRequestError("fixture must be an object")
    required = ("fixture_id", "kickoff_utc", "home_team_id", "away_team_id")
    missing = [key for key in required if fixture.get(key) in (None, "")]
    if missing:
        raise LifecycleRequestError(f"fixture missing required verified identity fields: {missing}")
    for key in ("home_team_id", "away_team_id"):
        value = fixture[key]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise LifecycleRequestError(f"{key} must be a positive integer")
    if fixture["home_team_id"] == fixture["away_team_id"]:
        raise LifecycleRequestError("home_team_id and away_team_id must be distinct")
    return dict(fixture)


def _validate_run1_attestation(freeze: Mapping[str, Any], postmortem: Mapping[str, Any]) -> dict:
    if not isinstance(freeze, Mapping) or not isinstance(postmortem, Mapping):
        raise LifecycleRequestError("RUN2L requires both run1_freeze and run1_postmortem objects")
    required_freeze = ("selected_class", "payload_sha256", "server_run_id",
                       "model_version", "acquisition_id", "analysis_id")
    missing = [key for key in required_freeze if freeze.get(key) in (None, "")]
    if missing:
        raise LifecycleRequestError(f"RUN2L freeze attestation missing fields: {missing}")
    if freeze.get("selected_class") not in {"1", "X", "2"}:
        raise LifecycleRequestError("RUN2L freeze selected_class must be 1, X, or 2")
    digest = str(freeze.get("payload_sha256", ""))
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise LifecycleRequestError("RUN2L freeze payload_sha256 must be lowercase SHA-256")
    if not postmortem.get("postmortem_id"):
        raise LifecycleRequestError("RUN2L requires a completed Run1 postmortem_id")
    hypotheses = postmortem.get("hypotheses")
    if not isinstance(hypotheses, list):
        raise LifecycleRequestError("RUN2L postmortem hypotheses must be a list")
    required_domains = {
        "scoring_pathways", "conceding_pathways", "opponent_response",
        "lineups_availability", "player_roles_minutes", "home_away_context",
        "score_state_transitions", "set_pieces", "keeper_finishing_variance",
        "source_conflicts", "model_uncertainty",
    }
    seen = {row.get("domain") for row in hypotheses if isinstance(row, Mapping)}
    if not required_domains.issubset(seen):
        raise LifecycleRequestError("RUN2L postmortem is missing mandatory failure-review domains")
    if any(row.get("status") not in {"EVIDENCED", "ESTIMATED", "REJECTED", "UNKNOWN"}
           for row in hypotheses if isinstance(row, Mapping)):
        raise LifecycleRequestError("RUN2L postmortem contains an invalid hypothesis status")
    return {
        "freeze": dict(freeze),
        "freeze_sha256": canonical_sha256(dict(freeze)),
        "postmortem": dict(postmortem),
        "postmortem_sha256": canonical_sha256(dict(postmortem)),
        "attestation_limit": "CALLER_SUPPLIED_NOT_SERVER_VERIFIED",
    }


def acquire_one_run(*, fixture: Mapping[str, Any], run_label: str,
                    season: int | None = None, timeout_seconds: float = 20.0,
                    run1_freeze: Mapping[str, Any] | None = None,
                    run1_postmortem: Mapping[str, Any] | None = None) -> dict:
    """Acquire RUN1 only; RUN2L remains blocked until server-authenticated orchestration exists."""
    normalized_fixture = _validate_fixture(fixture)
    if run_label not in {"RUN1", "RUN2L"}:
        raise LifecycleRequestError("run_label must be RUN1 or RUN2L")
    attestation = None
    if run_label == "RUN1":
        if run1_freeze is not None or run1_postmortem is not None:
            raise LifecycleRequestError("RUN1 must start without prior-run freeze/postmortem inputs")
    else:
        # Caller-provided JSON is not a server-authenticated execution record.
        # Until the native coordinator persists and verifies Run1 freeze and
        # postmortem state, RUN2L acquisition is blocked before any provider call.
        raise LifecycleRequestError(
            "RUN2L is blocked: server-authenticated Run1 execution, freeze, and postmortem are not connected"
        )

    evidence = acquire_professional_evidence_run(
        fixture=normalized_fixture, run_label=run_label,
        season=season, timeout_seconds=timeout_seconds,
    )
    if evidence.get("run_label") != run_label:
        raise LifecycleRequestError("provider adapter returned a mismatched run label")
    windows = evidence.get("windows") or {}
    expected = ({"run1_home_all_venue", "run1_away_all_venue"} if run_label == "RUN1"
                else {"run2l_home_home", "run2l_away_away"})
    if set(windows) != expected:
        raise LifecycleRequestError("single-run adapter returned unexpected or cross-run windows")
    counts = evidence.get("sample_counts") or {}
    if set(counts) != expected:
        raise LifecycleRequestError("single-run adapter sample-count keys do not match requested run")
    return {
        "status": "ONE_RUN_ACQUISITION_COMPLETED" if evidence.get("status") == "ACQUIRED_TARGET_MET"
                  else "ONE_RUN_ACQUISITION_PARTIAL",
        "run_label": run_label,
        "fixture": normalized_fixture,
        "acquisition": evidence,
        "run1_attestation": attestation,
        "next_required_step": (
            "ANALYZE_AND_BUILD_RUN1_ENGINE_INPUTS_THEN_VERIFY_SERVER_CONSUMPTION_FREEZE_AND_POSTMORTEM"
            if run_label == "RUN1" else
            "ANALYZE_AND_BUILD_RUN2L_ENGINE_INPUTS_THEN_VERIFY_SERVER_CONSUMPTION_AND_FUSION_GATES"
        ),
        "four_engine_execution": "NOT_EXECUTED",
        "scientific_fusion": "NOT_EXECUTED",
        "prediction_release": "BLOCKED",
        "release_blockers": [
            "native feature-to-four-engine input builder is not connected to this acquisition route",
            "exact stadium-local T-10 capture is not implemented in this route",
            "chronological calibration and central fusion are not executed by this route",
            "RUN2L caller-supplied freeze/postmortem attestation is not server-authenticated",
        ],
    }
