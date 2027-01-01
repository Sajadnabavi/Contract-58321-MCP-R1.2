"""AMD388 evidence-backed behavioral probability effect layer.

Numeric behavioral/strength/tactical features must alter 1/X/2 probabilities,
not merely appear in diagnostics. Effects are applied only with a separately
validated chronological coefficient artifact. No coefficient or UNKNOWN is
silently defaulted. This module is a fail-closed calibrated transform; it does
not itself prove that upstream feature acquisition is complete.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from typing import Any, Mapping

CLASSES = ("p1", "px", "p2")
REQUIRED_FEATURES = (
    "league_team_dna_strength",
    "opponent_adjusted_recent_form",
    "home_advantage",
    "chance_access",
    "chance_conversion",
    "equalizer_access",
    "equalizer_conversion",
    "lead_protection",
    "lead_loss_hazard",
    "draw_recovery",
    "late_equalizer_hazard",
    "score_state_transition",
    "player_lineup_availability",
    "coach_bench_tactical_response",
    "phase_specific_performance",
)


class BehavioralEffectGateError(ValueError):
    pass


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BehavioralEffectGateError(f"{label}: finite numeric value required")
    result = float(value)
    if not math.isfinite(result):
        raise BehavioralEffectGateError(f"{label}: finite numeric value required")
    return result


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def apply_behavioral_probability_effects(
    base_probabilities: Mapping[str, Any],
    features: Mapping[str, Any],
    coefficient_artifact: Mapping[str, Any],
    *,
    run_id: str,
    engine_id: str,
) -> dict[str, Any]:
    """Apply calibrated feature effects in log-probability space, preserving mass.

    Artifact schema is intentionally strict. Each feature is a signed,
    standardized, source-backed numeric value. Coefficients are class-specific
    log-odds effects fitted and validated on chronological holdout data.
    """
    if run_id not in {"RUN1", "RUN2L"}:
        raise BehavioralEffectGateError("run_id must be RUN1 or RUN2L")
    if not isinstance(engine_id, str) or not engine_id.strip():
        raise BehavioralEffectGateError("engine_id is required")

    aliases = {"p1": ("p1", "1"), "px": ("px", "X", "x"), "p2": ("p2", "2")}
    base = {}
    for cls, keys in aliases.items():
        key = next((k for k in keys if k in base_probabilities), None)
        if key is None:
            raise BehavioralEffectGateError(f"base probability {cls} missing")
        value = _finite(base_probabilities[key], f"base.{cls}")
        if value <= 0 or value > 1:
            raise BehavioralEffectGateError(f"base.{cls} must be in (0,1]")
        base[cls] = value
    if abs(sum(base.values()) - 1.0) > 1e-8:
        raise BehavioralEffectGateError("base 1/X/2 probabilities must sum to one")

    required_artifact = {
        "artifact_id", "method", "train_end_utc", "holdout_start_utc",
        "holdout_end_utc", "holdout_matches", "chronological_no_leakage",
        "evidence_sha256", "feature_schema", "coefficients", "engine_run_scope",
    }
    if not isinstance(coefficient_artifact, Mapping) or set(coefficient_artifact) != required_artifact:
        raise BehavioralEffectGateError("coefficient artifact schema missing or contains unknown fields")
    art = dict(coefficient_artifact)
    if art["method"] != "CHRONOLOGICAL_ROLLING_ORIGIN_LOG_PROBABILITY":
        raise BehavioralEffectGateError("unsupported coefficient fitting method")
    if art["chronological_no_leakage"] is not True:
        raise BehavioralEffectGateError("chronological no-leakage proof required")
    if not isinstance(art["artifact_id"], str) or not art["artifact_id"].strip():
        raise BehavioralEffectGateError("artifact_id required")
    if isinstance(art["holdout_matches"], bool) or not isinstance(art["holdout_matches"], int) or art["holdout_matches"] < 100:
        raise BehavioralEffectGateError("at least 100 chronological holdout matches required")
    if not isinstance(art["evidence_sha256"], str) or len(art["evidence_sha256"]) != 64:
        raise BehavioralEffectGateError("coefficient evidence SHA-256 required")
    for field in ("train_end_utc", "holdout_start_utc", "holdout_end_utc"):
        if not isinstance(art[field], str) or not art[field].strip():
            raise BehavioralEffectGateError(f"{field} required")
    # ISO-8601 lexical ordering is valid for normalized UTC timestamps only.
    if not art["train_end_utc"] < art["holdout_start_utc"] <= art["holdout_end_utc"]:
        raise BehavioralEffectGateError("training and holdout windows overlap or are unordered")
    if art["engine_run_scope"] != f"{engine_id}:{run_id}":
        raise BehavioralEffectGateError("coefficient artifact is not scoped to this exact engine/run")

    schema = art["feature_schema"]
    coeffs = art["coefficients"]
    if not isinstance(schema, dict) or set(schema) != set(REQUIRED_FEATURES):
        raise BehavioralEffectGateError("all behavioral/strength feature definitions are required")
    if not isinstance(coeffs, dict) or set(coeffs) != set(REQUIRED_FEATURES):
        raise BehavioralEffectGateError("all feature coefficient rows are required")
    if not isinstance(features, Mapping) or set(features) != set(REQUIRED_FEATURES):
        raise BehavioralEffectGateError("all required numeric features must be supplied; UNKNOWN is not zero")
    effects = {cls: 0.0 for cls in CLASSES}
    consumed = {}
    source_ids = set()
    for name in REQUIRED_FEATURES:
        item = features[name]
        if not isinstance(item, Mapping) or set(item) != {"value", "status", "source_ids", "feature_sha256"}:
            raise BehavioralEffectGateError(f"{name}: malformed provenance-bearing feature")
        if item["status"] != "VERIFIED_NUMERIC":
            raise BehavioralEffectGateError(f"{name}: feature is not verified numeric")
        value = _finite(item["value"], name)
        ids = item["source_ids"]
        if not isinstance(ids, list) or not ids or any(not isinstance(x, str) or not x.strip() for x in ids):
            raise BehavioralEffectGateError(f"{name}: source IDs required")
        if item["feature_sha256"] != _digest({"name": name, "value": value, "source_ids": ids}):
            raise BehavioralEffectGateError(f"{name}: feature hash mismatch")
        definition = schema[name]
        if not isinstance(definition, dict) or set(definition) != {"mean", "scale"}:
            raise BehavioralEffectGateError(f"{name}: invalid standardization definition")
        mean = _finite(definition["mean"], f"{name}.mean")
        scale = _finite(definition["scale"], f"{name}.scale")
        if scale <= 0:
            raise BehavioralEffectGateError(f"{name}: scale must be positive")
        z = (value - mean) / scale
        row = coeffs[name]
        if not isinstance(row, dict) or set(row) != set(CLASSES):
            raise BehavioralEffectGateError(f"{name}: coefficients must cover 1/X/2")
        for cls in CLASSES:
            effects[cls] += _finite(row[cls], f"{name}.{cls}") * z
        source_ids.update(ids)
        consumed[name] = {"value": value, "standardized_value": z, "source_ids": list(ids)}

    # Stable softmax on log probabilities; no averaging or forced draw quota.
    logits = {cls: math.log(base[cls]) + effects[cls] for cls in CLASSES}
    peak = max(logits.values())
    exp = {cls: math.exp(logits[cls] - peak) for cls in CLASSES}
    total = sum(exp.values())
    probabilities = {cls: exp[cls] / total for cls in CLASSES}
    fingerprint = _digest({
        "base": base, "features": consumed, "artifact": art,
        "run_id": run_id, "engine_id": engine_id,
    })
    return {
        "status": "BEHAVIORAL_STRENGTH_TACTICAL_EFFECTS_NUMERICALLY_CONSUMED",
        "run_id": run_id, "engine_id": engine_id,
        "base_probabilities": base, "probabilities": probabilities,
        "class_logit_effects": effects, "consumed_features": consumed,
        "source_ids": sorted(source_ids), "coefficient_artifact_id": art["artifact_id"],
        "holdout_matches": art["holdout_matches"],
        "consumption_sha256": fingerprint,
        "normalization": "SOFTMAX_OF_BASE_LOG_PROBABILITY_PLUS_VALIDATED_FEATURE_EFFECTS",
        "prediction_release_status": "NOT_AUTHORIZED_WITHOUT_UPSTREAM_DUAL_RUN_AND_EIGHT_VECTOR_GATES",
    }
