"""AMD303 runtime consumers for independently validated xG registries."""
from __future__ import annotations
import math
from typing import Any, Mapping, Sequence

from contract58321_xg_training import RUN_SCOPES, FEATURES, XGTrainingError


def predict_xg_rates(registry: Sequence[Mapping[str, Any]], run_id: str,
                     home_features: Mapping[str, Mapping[str, float]],
                     away_features: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    """Apply one run's complete frozen home/away xG models; never borrow runs."""
    if run_id not in RUN_SCOPES:
        raise XGTrainingError("run_id must be RUN1 or RUN2L")
    if not registry:
        raise XGTrainingError("validated xG coefficient registry is required")
    if any(r.get("run_id") != run_id for r in registry):
        raise XGTrainingError("cross-run coefficient contamination")
    if any(r.get("registry_status") != "VALIDATED_HOLDOUT" for r in registry):
        raise XGTrainingError("coefficient rows are not marked as holdout-validated")
    validations = {r.get("validation_id") for r in registry}
    models = {r.get("model_id") for r in registry}
    if len(validations) != 1 or None in validations or len(models) != 2 or None in models:
        raise XGTrainingError("registry must contain exactly two independently identified target models")
    expected_scopes = RUN_SCOPES[run_id]
    output = {}
    target_model_ids = {}
    for target, features in (("HOME", home_features), ("AWAY", away_features)):
        rows = [r for r in registry if r.get("target") == target]
        target_model_ids[target] = {r.get("model_id") for r in rows}
        by_key = {(r.get("scope"), r.get("feature")): r for r in rows}
        expected = {(scope, feature) for scope in expected_scopes for feature in FEATURES}
        expected.add(("GLOBAL", "__INTERCEPT__"))
        if set(by_key) != expected:
            raise XGTrainingError(f"{target}: incomplete or duplicated xG coefficient registry")
        z = float(by_key[("GLOBAL", "__INTERCEPT__")]["coefficient"])
        for scope in expected_scopes:
            if scope not in features:
                raise XGTrainingError(f"{target}: missing feature scope {scope}")
            for feature in FEATURES:
                record = by_key[(scope, feature)]
                value = features[scope].get(feature)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                    raise XGTrainingError(f"{target}: invalid or UNKNOWN feature {scope}.{feature}")
                coef, center, scale = (float(record[k]) for k in ("coefficient", "center", "scale"))
                if not all(math.isfinite(x) for x in (coef, center, scale)) or scale <= 0:
                    raise XGTrainingError("invalid coefficient normalization")
                z += coef * (float(value) - center) / scale
        rate = math.expm1(z)
        if not math.isfinite(rate) or not 0.05 <= rate <= 5.0:
            raise XGTrainingError("predicted xG rate outside registered training support")
        if len(target_model_ids[target]) != 1 or None in target_model_ids[target]:
            raise XGTrainingError(f"{target}: mixed or missing model identity")
        output[target] = rate
    if target_model_ids["HOME"] == target_model_ids["AWAY"]:
        raise XGTrainingError("home and away target models must be independently fitted")
    return {
        "status": "EXECUTED_VALIDATED_XG_RUNTIME",
        "run_id": run_id,
        "lambda_home": output["HOME"],
        "lambda_away": output["AWAY"],
        "validation_id": next(iter(validations)),
        "model_ids": sorted(models),
        "numeric_consumer": ["native_score_core", "stateful_tactical_mc"],
        "limitations": ["Pathway and event-runtime adapters require their own stage-specific calibrated mappings."],
    }


def apply_xg_rates_to_goal_config(config: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copied goal-rate config; caller must bind/hash it in the engine manifest."""
    if result.get("status") != "EXECUTED_VALIDATED_XG_RUNTIME":
        raise XGTrainingError("only validated xG runtime output can alter a goal config")
    if not isinstance(config, Mapping):
        raise XGTrainingError("engine config must be an object")
    out = dict(config)
    if "home_lambda" in out and "away_lambda" in out:
        out["home_lambda"], out["away_lambda"] = result["lambda_home"], result["lambda_away"]
    elif "home_lambda90" in out and "away_lambda90" in out:
        out["home_lambda90"], out["away_lambda90"] = result["lambda_home"], result["lambda_away"]
    else:
        raise XGTrainingError("unsupported goal-rate consumer schema")
    return out


def numeric_impact(before: Mapping[str, float], after: Mapping[str, float]) -> dict[str, Any]:
    """Audit that a feature perturbation reaches the numerical forecast vector."""
    keys = ("1", "X", "2")
    if set(before) != set(keys) or set(after) != set(keys):
        raise ValueError("both probability vectors must contain exactly 1/X/2")
    for vector in (before, after):
        vals = [vector[k] for k in keys]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in vals):
            raise ValueError("probabilities must be finite and non-negative")
        if not math.isclose(sum(vals), 1.0, rel_tol=0, abs_tol=1e-8):
            raise ValueError("probability vector must sum to one")
    delta = {k: float(after[k]) - float(before[k]) for k in keys}
    return {"status": "NUMERICAL_IMPACT_OBSERVED" if any(abs(v) > 1e-12 for v in delta.values()) else "NO_NUMERICAL_IMPACT",
            "probability_delta": delta, "l1_change": sum(abs(v) for v in delta.values())}
