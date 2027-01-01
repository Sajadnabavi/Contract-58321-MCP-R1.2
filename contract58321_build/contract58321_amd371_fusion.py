"""AMD371 calibrated eight-vector fusion; fail-closed without holdout proof."""
from __future__ import annotations
import hashlib, json, math
from contract58321_amd373_double_chance_validation import evaluate_double_chance, DoubleChanceGateError

CLASSES = ("p1", "px", "p2")
ENGINES = ("native_score_core", "scoring_conceding_pathways",
           "event_player_coach_bench_runtime", "stateful_tactical_mc")
RUNS = ("run1", "run2l")

class FusionGateError(ValueError):
    pass

def _vector(raw, label):
    if not isinstance(raw, dict):
        raise FusionGateError(f"{label}: probability vector is missing")
    aliases = {"p1": ("p1", "1"), "px": ("px", "X", "x"), "p2": ("p2", "2")}
    out = {}
    for cls, keys in aliases.items():
        found = next((raw[k] for k in keys if k in raw), None)
        if isinstance(found, bool) or not isinstance(found, (int, float)) or not math.isfinite(found) or found < 0:
            raise FusionGateError(f"{label}: invalid {cls} probability")
        out[cls] = float(found)
    total = sum(out.values())
    if abs(total - 1.0) > 1e-8:
        raise FusionGateError(f"{label}: vector sums to {total}, not 1")
    return out

def collect_eight_vectors(engine_output):
    engines = engine_output.get("engines") if isinstance(engine_output, dict) else None
    if not isinstance(engines, dict):
        raise FusionGateError("four-engine output missing")
    result = {}
    for engine in ENGINES:
        branch = engines.get(engine)
        if not isinstance(branch, dict):
            raise FusionGateError(f"{engine}: engine output missing")
        for run in RUNS:
            payload = branch.get(run)
            if not isinstance(payload, dict):
                raise FusionGateError(f"{engine}:{run}: output missing")
            candidates = (
                payload.get("distribution"), payload.get("vector"),
                payload.get("probabilities"),
            )
            raw = next((x for x in candidates if isinstance(x, dict)), None)
            if raw is None:
                raise FusionGateError(f"{engine}:{run}: no probability vector found")
            result[f"{engine}:{run}"] = _vector(raw, f"{engine}:{run}")
    if len(result) != 8:
        raise FusionGateError("exactly eight independent vectors are required")
    return result

def fuse_eight_vectors(vectors, calibration):
    """Linear probability pool with eight independently calibrated weights."""
    required = {"calibration_id", "method", "holdout_start", "holdout_end",
                "holdout_matches", "chronological_no_leakage", "evidence_sha256",
                "weights", "double_chance_validation"}
    if not isinstance(calibration, dict) or set(calibration) != required:
        raise FusionGateError("chronological calibration artifact is missing or malformed")
    if calibration["method"] != "CHRONOLOGICAL_ROLLING_ORIGIN" or calibration["chronological_no_leakage"] is not True:
        raise FusionGateError("calibration must prove chronological rolling-origin holdout without leakage")
    if not isinstance(calibration["calibration_id"], str) or not calibration["calibration_id"].strip():
        raise FusionGateError("calibration_id is required")
    if not isinstance(calibration["evidence_sha256"], str) or len(calibration["evidence_sha256"]) != 64:
        raise FusionGateError("calibration evidence SHA-256 is required")
    if not isinstance(calibration["holdout_matches"], int) or isinstance(calibration["holdout_matches"], bool) or calibration["holdout_matches"] < 30:
        raise FusionGateError("at least 30 chronological holdout matches are required")
    if not all(isinstance(calibration[k], str) and calibration[k] for k in ("holdout_start", "holdout_end")):
        raise FusionGateError("holdout date boundaries are required")
    expected = {f"{e}:{r}" for e in ENGINES for r in RUNS}
    weights = calibration["weights"]
    if not isinstance(weights, dict) or set(weights) != expected:
        raise FusionGateError("calibration must assign exactly one weight to each of eight vectors")
    clean = {}
    for key, value in weights.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise FusionGateError(f"{key}: invalid calibration weight")
        clean[key] = float(value)
    if abs(sum(clean.values()) - 1.0) > 1e-8:
        raise FusionGateError("eight calibration weights must sum to one")
    if not isinstance(vectors, dict) or set(vectors) != expected:
        raise FusionGateError("fusion input must contain exactly the eight required vectors")
    # Validate again at the public fusion boundary. Callers may bypass the
    # collector, so malformed mass, NaN, bools and negative values must fail here.
    validated_vectors = {
        key: _vector(vectors[key], key)
        for key in sorted(expected)
    }
    pooled = {
        cls: sum(clean[key] * validated_vectors[key][cls] for key in expected)
        for cls in CLASSES
    }
    total = sum(pooled.values())
    if not math.isfinite(total) or total <= 0:
        raise FusionGateError("fused probability mass is invalid")
    pooled = {k: v / total for k, v in pooled.items()}
    fingerprint = hashlib.sha256(json.dumps(
        {"calibration": calibration, "vectors": validated_vectors},
        sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()).hexdigest()
    try:
        dc = evaluate_double_chance(
            {"1": pooled["p1"], "X": pooled["px"], "2": pooled["p2"]},
            calibration["double_chance_validation"],
        )
    except DoubleChanceGateError as exc:
        raise FusionGateError(f"Double Chance validation failed closed: {exc}") from exc
    return {
        "status": "EIGHT_VECTOR_CHRONOLOGICALLY_CALIBRATED_LINEAR_POOL",
        "probabilities": pooled,
        "double_chance": dc,
        "weights": clean,
        "calibration_id": calibration["calibration_id"],
        "holdout_matches": calibration["holdout_matches"],
        "fusion_input_sha256": fingerprint,
        "method": "weighted linear probability pool; weights supplied by chronological holdout calibration",
    }
