"""AMD303 runtime consumers for independently validated xG registries."""
from __future__ import annotations
import math, json, hashlib
from datetime import datetime, timezone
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
    def digest(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),default=str,allow_nan=False).encode()).hexdigest()
    validations = {r.get("validation_id") for r in registry}
    models = {r.get("model_id") for r in registry}
    if len(validations) != 1 or None in validations or len(models) != 2 or None in models:
        raise XGTrainingError("registry must contain exactly two independently identified target models")
    expected_scopes = RUN_SCOPES[run_id]
    required_proof=("model_sha256","ridge","training_n","holdout_n","training_match_ids",
        "holdout_match_ids","training_start_utc","training_end_utc","holdout_start_utc",
        "holdout_end_utc","data_fingerprint","source_fingerprint","source_record_ids",
        "baseline_brier","model_brier","baseline_logloss","model_logloss")
    for target in ("HOME","AWAY"):
        target_rows=[x for x in registry if x.get("target")==target]
        if not target_rows or any(any(k not in x for k in required_proof) for x in target_rows):
            raise XGTrainingError(f"{target}: missing verifiable chronological holdout proof")
        proof={k:target_rows[0][k] for k in required_proof}
        if any(any(x.get(k)!=v for k,v in proof.items()) for x in target_rows):
            raise XGTrainingError(f"{target}: inconsistent validation proof across coefficient rows")
        if (not isinstance(proof["training_n"],int) or proof["training_n"]<200 or
            not isinstance(proof["holdout_n"],int) or proof["holdout_n"]<100):
            raise XGTrainingError(f"{target}: registry does not meet minimum 200/100 train/holdout")
        train_ids=proof["training_match_ids"]; holdout_ids=proof["holdout_match_ids"]
        source_ids=proof["source_record_ids"]
        if (not isinstance(train_ids,list) or len(train_ids)!=proof["training_n"] or len(set(train_ids))!=len(train_ids)
            or not isinstance(holdout_ids,list) or len(holdout_ids)!=proof["holdout_n"] or len(set(holdout_ids))!=len(holdout_ids)
            or set(train_ids)&set(holdout_ids)):
            raise XGTrainingError(f"{target}: invalid chronological train/holdout identity lists")
        if not isinstance(source_ids,list) or len(source_ids)!=proof["training_n"]+proof["holdout_n"] or any(not str(x) for x in source_ids):
            raise XGTrainingError(f"{target}: missing source record lineage")
        try:
            parsed=[datetime.fromisoformat(proof[k].replace("Z","+00:00"))
                for k in ("training_start_utc","training_end_utc","holdout_start_utc","holdout_end_utc")]
            if any(x.tzinfo is None or x.utcoffset() is None for x in parsed):
                raise ValueError("timezone-aware timestamps required")
            ts=[x.astimezone(timezone.utc) for x in parsed]
        except Exception as exc:
            raise XGTrainingError("invalid chronological proof timestamps") from exc
        if not (ts[0]<=ts[1]<ts[2]<=ts[3]):
            raise XGTrainingError(f"{target}: training and holdout windows are not chronological")
        metrics=[float(proof[k]) for k in ("baseline_brier","model_brier","baseline_logloss","model_logloss")]
        if not all(math.isfinite(x) and x>=0 for x in metrics) or not (metrics[1]<metrics[0] and metrics[3]<metrics[2]):
            raise XGTrainingError(f"{target}: holdout does not beat both baseline metrics")
        if digest(train_ids+holdout_ids)!=proof["data_fingerprint"] or digest(source_ids)!=proof["source_fingerprint"]:
            raise XGTrainingError(f"{target}: data/source fingerprint mismatch")
        by={(x.get("scope"),x.get("feature")):x for x in target_rows}
        expected={(scope,feature) for scope in expected_scopes for feature in FEATURES}|{("GLOBAL","__INTERCEPT__")}
        if set(by)!=expected:
            raise XGTrainingError(f"{target}: incomplete registry for model hash verification")
        names=[(scope,feature) for scope in expected_scopes for feature in FEATURES]
        means=[float(by[(scope,feature)]["center"]) for scope,feature in names]
        scales=[float(by[(scope,feature)]["scale"]) for scope,feature in names]
        beta=[float(by[("GLOBAL","__INTERCEPT__")]["coefficient"])]+[float(by[(scope,feature)]["coefficient"]) for scope,feature in names]
        ridge=float(proof["ridge"])
        model_hash=digest({"names":names,"means":means,"scales":scales,"beta":beta,"ridge":ridge})
        if model_hash!=proof["model_sha256"] or "AMD303-XG-"+model_hash[:16] not in {x.get("model_id") for x in target_rows}:
            raise XGTrainingError(f"{target}: coefficient payload does not match fitted model identity")
    proof0=next(x for x in registry if x.get("target")=="HOME")
    expected_validation=digest({"run":run_id,"train":proof0["training_match_ids"],
        "holdout":proof0["holdout_match_ids"],
        "model":[proof0["model_brier"],proof0["model_logloss"]],
        "baseline":[proof0["baseline_brier"],proof0["baseline_logloss"]]})
    if expected_validation not in validations:
        raise XGTrainingError("validation ID does not match chronological holdout proof")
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
