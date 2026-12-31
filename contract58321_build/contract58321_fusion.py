"""AMD330 central Scientific Fusion & Decision Center.

The center accepts only four-engine, out-of-fold probability packages and a
chronological calibration/holdout corpus. It never invents weights. Calibration
metadata is provenance-checked here; the upstream source truth still requires
authenticated acquisition and audit.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from typing import Any, Mapping, Sequence

import numpy as np
from scipy.optimize import minimize

ENGINE_NAMES = (
    "native_score_core",
    "scoring_conceding_pathways",
    "event_player_coach_bench_runtime",
    "stateful_tactical_mc",
)
CLASSES = ("1", "X", "2")


class FusionBlocked(ValueError):
    """Raised when calibrated, chronological, four-engine fusion is not proven."""


def _canonical_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")
    return sha256(raw).hexdigest()


def _utc(value: Any) -> str:
    from datetime import datetime, timezone
    if not isinstance(value, str):
        raise FusionBlocked("kickoff_utc must be a timezone-aware ISO-8601 string")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FusionBlocked("invalid kickoff_utc") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise FusionBlocked("kickoff_utc requires an explicit timezone")
    return dt.astimezone(timezone.utc).isoformat()


def _vector(value: Any, label: str) -> np.ndarray:
    if not isinstance(value, Mapping) or set(value) != set(CLASSES):
        raise FusionBlocked(f"{label} must contain exactly 1/X/2 probabilities")
    p = np.asarray([value[k] for k in CLASSES], dtype=float)
    if not np.all(np.isfinite(p)) or np.any(p < 0) or np.any(p > 1):
        raise FusionBlocked(f"{label} contains invalid probabilities")
    if abs(float(p.sum()) - 1.0) > 1e-8:
        raise FusionBlocked(f"{label} probabilities must sum to one")
    if np.any(p <= 0):
        raise FusionBlocked(f"{label} must use strictly positive probabilities for log-loss calibration")
    return p


def _validate_rows(rows: Sequence[Mapping[str, Any]], label: str) -> tuple[list[dict], np.ndarray, np.ndarray, dict]:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise FusionBlocked(f"{label} corpus is empty")
    normalized, y, x = [], [], []
    seen = set()
    model_identity = None
    for i, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise FusionBlocked(f"{label}[{i}] must be an object")
        match_id = str(row.get("match_id", "")).strip()
        if not match_id or match_id in seen:
            raise FusionBlocked(f"{label}: missing or duplicate match_id")
        seen.add(match_id)
        kickoff = _utc(row.get("kickoff_utc"))
        actual = row.get("actual_class")
        if actual not in CLASSES:
            raise FusionBlocked(f"{label}:{match_id}: actual_class must be 1/X/2")
        if row.get("out_of_fold") is not True:
            raise FusionBlocked(f"{label}:{match_id}: prediction is not proven out-of-fold")
        if row.get("evidence_class") not in {"REAL", "VERIFIED_DERIVED"}:
            raise FusionBlocked(f"{label}:{match_id}: only REAL/VERIFIED_DERIVED outcomes are eligible")
        digest = str(row.get("evidence_sha256", ""))
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise FusionBlocked(f"{label}:{match_id}: evidence_sha256 is invalid")
        identities = row.get("engine_model_sha256")
        if not isinstance(identities, Mapping) or set(identities) != set(ENGINE_NAMES):
            raise FusionBlocked(f"{label}:{match_id}: exact engine source identities are mandatory")
        identities = {name: str(identities[name]) for name in ENGINE_NAMES}
        if any(len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value)
               for value in identities.values()):
            raise FusionBlocked(f"{label}:{match_id}: engine source identity must be SHA-256")
        if model_identity is None:
            model_identity = identities
        elif identities != model_identity:
            raise FusionBlocked(f"{label}:{match_id}: engine source identities changed inside corpus")
        predictions = row.get("engine_probabilities")
        if not isinstance(predictions, Mapping) or set(predictions) != set(ENGINE_NAMES):
            raise FusionBlocked(f"{label}:{match_id}: all four engine predictions are mandatory")
        vectors = [_vector(predictions[name], f"{label}:{match_id}:{name}") for name in ENGINE_NAMES]
        x.append(np.stack(vectors, axis=0))
        y.append(CLASSES.index(actual))
        normalized.append({**dict(row), "kickoff_utc": kickoff})
    ordered = [r["kickoff_utc"] for r in normalized]
    if ordered != sorted(ordered):
        raise FusionBlocked(f"{label} rows must be chronological oldest-first")
    return normalized, np.asarray(y, dtype=int), np.stack(x, axis=0), model_identity


def _log_loss(y: np.ndarray, p: np.ndarray) -> float:
    return float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y], 1e-15, 1.0))))


def _brier(y: np.ndarray, p: np.ndarray) -> float:
    onehot = np.eye(3)[y]
    return float(np.mean(np.sum((p - onehot) ** 2, axis=1)))


def _ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    onehot = np.eye(3)[y]
    errors = []
    for cls in range(3):
        conf = p[:, cls]
        correct = onehot[:, cls]
        edges = np.linspace(0.0, 1.0, bins + 1)
        for j in range(bins):
            mask = (conf >= edges[j]) & (conf < edges[j + 1] if j < bins - 1 else conf <= edges[j + 1])
            if np.any(mask):
                errors.append(float(mask.mean()) * abs(float(conf[mask].mean()) - float(correct[mask].mean())))
    return float(sum(errors) / 3.0)


def fit_fusion_calibration(*, calibration_rows: Sequence[Mapping[str, Any]],
                           holdout_rows: Sequence[Mapping[str, Any]],
                           minimum_calibration_matches: int = 100,
                           minimum_holdout_matches: int = 50,
                           maximum_holdout_ece: float = 0.08) -> dict:
    """Fit convex weights on earlier OOF data; validate once on later holdout."""
    train, y_train, x_train, train_identity = _validate_rows(calibration_rows, "calibration")
    holdout, y_holdout, x_holdout, holdout_identity = _validate_rows(holdout_rows, "holdout")
    if train_identity != holdout_identity:
        raise FusionBlocked("engine source identities differ between calibration and holdout")
    if len(train) < minimum_calibration_matches or len(holdout) < minimum_holdout_matches:
        raise FusionBlocked("chronological calibration/holdout sample minimum not met")
    if set(r["match_id"] for r in train) & set(r["match_id"] for r in holdout):
        raise FusionBlocked("calibration and holdout match IDs overlap")
    if train[-1]["kickoff_utc"] >= holdout[0]["kickoff_utc"]:
        raise FusionBlocked("holdout must be strictly later than the entire calibration corpus")

    # Optimize a convex linear pool by proper scoring rule, constrained to simplex.
    def objective(weights: np.ndarray) -> float:
        pooled = np.einsum("e,nec->nc", weights, x_train)
        return _log_loss(y_train, pooled)

    initial = np.full(len(ENGINE_NAMES), 1.0 / len(ENGINE_NAMES))
    result = minimize(objective, initial, method="SLSQP",
                      bounds=[(0.0, 1.0)] * len(ENGINE_NAMES),
                      constraints=({"type": "eq", "fun": lambda w: float(w.sum() - 1.0)},),
                      options={"maxiter": 2000, "ftol": 1e-12})
    if not result.success or not np.all(np.isfinite(result.x)):
        raise FusionBlocked("fusion weight optimization did not converge")
    weights = np.clip(result.x, 0.0, 1.0)
    weights /= weights.sum()

    fused = np.einsum("e,nec->nc", weights, x_holdout)
    individual_losses = {
        name: _log_loss(y_holdout, x_holdout[:, i, :])
        for i, name in enumerate(ENGINE_NAMES)
    }
    fused_loss = _log_loss(y_holdout, fused)
    metrics = {
        "holdout_log_loss": fused_loss,
        "holdout_brier_score": _brier(y_holdout, fused),
        "holdout_ece_10_bins": _ece(y_holdout, fused),
        "single_engine_holdout_log_loss": individual_losses,
        "best_single_engine_log_loss": min(individual_losses.values()),
        "class_counts": {cls: int(np.sum(y_holdout == i)) for i, cls in enumerate(CLASSES)},
    }
    if any(count == 0 for count in metrics["class_counts"].values()):
        raise FusionBlocked("holdout must contain observed examples of all three 1/X/2 classes")
    if metrics["holdout_ece_10_bins"] > maximum_holdout_ece:
        raise FusionBlocked("holdout calibration error exceeds the release threshold")
    if fused_loss >= metrics["best_single_engine_log_loss"]:
        raise FusionBlocked("fusion does not outperform the best single engine on untouched chronological holdout")

    artifact = {
        "status": "CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED",
        "model": "convex_four_engine_log_loss_pool",
        "engine_order": list(ENGINE_NAMES),
        "engine_model_sha256": train_identity,
        "weights": {name: float(weights[i]) for i, name in enumerate(ENGINE_NAMES)},
        "calibration": {
            "match_count": len(train),
            "first_kickoff_utc": train[0]["kickoff_utc"],
            "last_kickoff_utc": train[-1]["kickoff_utc"],
            "match_ids_sha256": _canonical_hash([r["match_id"] for r in train]),
        },
        "holdout": {
            "match_count": len(holdout),
            "first_kickoff_utc": holdout[0]["kickoff_utc"],
            "last_kickoff_utc": holdout[-1]["kickoff_utc"],
            "match_ids_sha256": _canonical_hash([r["match_id"] for r in holdout]),
        },
        "metrics": metrics,
        "thresholds": {"maximum_holdout_ece": maximum_holdout_ece,
                       "must_beat_best_single_engine": True},
        "corpus_sha256": _canonical_hash({"calibration": train, "holdout": holdout}),
        "authentication_limit": "Input evidence metadata is checked; source truth and out-of-fold generation require upstream authenticated audit.",
    }
    artifact["artifact_sha256"] = _canonical_hash(artifact)
    return artifact


def fuse_run1_decision(*, engine_outputs: Mapping[str, Mapping[str, float]],
                         calibration_artifact: Mapping[str, Any],
                         current_engine_sha256: Mapping[str, str],
                         run1_margin_minimum: float = 0.02) -> dict:
    """Calibrate and select Run1 before the independent Run2-L acquisition."""
    if calibration_artifact.get("status") != "CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED":
        raise FusionBlocked("Run1 freeze requires a validated chronological calibration artifact")
    artifact = dict(calibration_artifact)
    supplied_hash = artifact.pop("artifact_sha256", None)
    if supplied_hash != _canonical_hash(artifact):
        raise FusionBlocked("calibration artifact SHA-256 integrity check failed")
    if dict(calibration_artifact.get("engine_model_sha256") or {}) != dict(current_engine_sha256):
        raise FusionBlocked("calibration artifact does not match the deployed four-engine source hashes")
    calibration = calibration_artifact.get("calibration") or {}
    holdout = calibration_artifact.get("holdout") or {}
    metrics = calibration_artifact.get("metrics") or {}
    if int(calibration.get("match_count", 0)) < 100 or int(holdout.get("match_count", 0)) < 50:
        raise FusionBlocked("minimum chronological calibration/holdout sample counts are not met")
    if float(metrics.get("holdout_ece_10_bins", 1.0)) > 0.08:
        raise FusionBlocked("chronological holdout ECE exceeds the release threshold")
    if float(metrics.get("holdout_log_loss", float("inf"))) >= float(
        metrics.get("best_single_engine_log_loss", float("-inf"))
    ):
        raise FusionBlocked("four-engine fusion does not outperform the best single engine on holdout")
    if set(engine_outputs) != set(ENGINE_NAMES):
        raise FusionBlocked("Run1 requires all four engine probability vectors")
    weights_map = calibration_artifact.get("weights") or {}
    if set(weights_map) != set(ENGINE_NAMES):
        raise FusionBlocked("calibration weights do not cover all four engines")
    weights = np.asarray([weights_map[name] for name in ENGINE_NAMES], dtype=float)
    if not np.all(np.isfinite(weights)) or np.any(weights < 0) or abs(float(weights.sum()) - 1.0) > 1e-8:
        raise FusionBlocked("calibration weights are invalid")
    vectors = np.stack([_vector(engine_outputs[name], f"{name}:run1") for name in ENGINE_NAMES], axis=0)
    pooled = np.einsum("e,ec->c", weights, vectors)
    probabilities = {cls: float(pooled[i]) for i, cls in enumerate(CLASSES)}
    ordered = sorted(probabilities.values(), reverse=True)
    margin = ordered[0] - ordered[1]
    if margin <= run1_margin_minimum:
        raise FusionBlocked("Run1 top-class margin <= 2 percentage points: deeper evidence recovery and recalculation required")
    selected = max(probabilities, key=probabilities.get)
    return {
        "status": "RUN1_CALIBRATED_DECISION_READY_FOR_SIGNED_FREEZE",
        "probabilities": probabilities,
        "top_margin": margin,
        "selected": selected,
        "calibration_artifact_sha256": supplied_hash,
        "calibration_corpus_sha256": calibration_artifact.get("corpus_sha256"),
        "engine_model_sha256": dict(current_engine_sha256),
        "freeze_authorized": False,
        "note": "A separate server-side calibration-corpus attestation is still required before durable Run1 freeze.",
    }


def fuse_decisions(*, engine_outputs: Mapping[str, Mapping[str, Mapping[str, float]]],
                   calibration_artifact: Mapping[str, Any],
                   current_engine_sha256: Mapping[str, str],
                   run1_margin_minimum: float = 0.02) -> dict:
    """Fuse both independent engine runs and enforce the contractual pick gates."""
    if calibration_artifact.get("status") != "CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED":
        raise FusionBlocked("no validated chronological fusion calibration artifact")
    if set(engine_outputs) != set(ENGINE_NAMES):
        raise FusionBlocked("all four engine outputs are required")
    weights_map = calibration_artifact.get("weights") or {}
    if set(weights_map) != set(ENGINE_NAMES):
        raise FusionBlocked("calibration artifact weights do not cover all four engines")
    expected_identity = calibration_artifact.get("engine_model_sha256")
    if not isinstance(current_engine_sha256, Mapping) or dict(current_engine_sha256) != expected_identity:
        raise FusionBlocked("current four-engine source SHA-256 differs from chronological calibration identity")
    artifact = dict(calibration_artifact)
    supplied_hash = artifact.pop("artifact_sha256", None)
    if supplied_hash != _canonical_hash(artifact):
        raise FusionBlocked("calibration artifact SHA-256 integrity check failed")
    weights = np.asarray([weights_map[name] for name in ENGINE_NAMES], dtype=float)
    if not np.all(np.isfinite(weights)) or np.any(weights < 0) or abs(float(weights.sum()) - 1.0) > 1e-8:
        raise FusionBlocked("calibration weights are invalid")

    runs = {}
    for run in ("run1", "run2l"):
        vectors = np.stack([_vector(engine_outputs[name].get(run), f"{name}:{run}")
                            for name in ENGINE_NAMES], axis=0)
        pooled = np.einsum("e,ec->c", weights, vectors)
        runs[run] = {cls: float(pooled[i]) for i, cls in enumerate(CLASSES)}

    ordered = sorted(runs["run1"].values(), reverse=True)
    margin = ordered[0] - ordered[1]
    if margin <= run1_margin_minimum:
        raise FusionBlocked("Run1 top-class margin <= 2 percentage points: deeper evidence recovery and recalculation required")
    run1_pick = max(runs["run1"], key=runs["run1"].get)

    # Run2-L is complementary and never permits a home-win selection.
    run2 = dict(runs["run2l"])
    run2["1"] = 0.0
    run2[run1_pick] = 0.0
    remaining = run2["X"] + run2["2"]
    if remaining <= 0:
        raise FusionBlocked("Run2-L has no remaining X/2 probability mass after hard-zero gates")
    run2["X"] /= remaining
    run2["2"] /= remaining
    run2_pick = "X" if run2["X"] >= run2["2"] else "2"
    return {
        "status": "SCIENTIFIC_FUSION_DECISIONS_VALIDATED",
        "calibration_artifact_sha256": supplied_hash,
        "run1": {"probabilities": runs["run1"], "top_margin": margin, "selected": run1_pick},
        "run2l": {"probabilities_before_hard_zero": runs["run2l"],
                  "probabilities_after_hard_zero": run2, "selected": run2_pick,
                  "hard_zeroed_classes": sorted({"1", run1_pick})},
        "prediction_release": "ELIGIBLE_FOR_FINAL_EVIDENCE_AND_RELEASE_GATES",
    }
