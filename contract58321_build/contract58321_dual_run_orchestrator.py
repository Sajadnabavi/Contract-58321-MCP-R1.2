"""AMD263: strict two-run evidence -> feature -> server-simulation state machine.

This module is the orchestration contract. Provider acquisition, feature engineering,
and remote simulation are injected adapters; no provider data or engine parameters
are fabricated here. Production callers must supply real adapters and a server
acknowledgement proving payload consumption.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
import re
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from contract58321_run2l_behavior import build_run2l_behavior_features
from contract58321_tactical_features import build_tactical_features

ENGINES = (
    "native_score_core",
    "scoring_conceding_pathways",
    "event_player_coach_bench_runtime",
    "stateful_tactical_mc",
)
CLASSES = ("1", "X", "2")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


class DualRunGateError(ValueError):
    """Raised when an evidence, ordering, independence or server-consumption gate fails."""


@dataclass(frozen=True)
class RunArtifact:
    label: str
    acquisition_id: str
    analysis_id: str
    parameter_ids: tuple[str, ...]
    payload_sha256: str
    server_run_id: str
    model_version: str
    probabilities: Mapping[str, float]


def canonical_sha256(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                     allow_nan=False, default=str).encode("utf-8")
    return sha256(raw).hexdigest()


def _aware_utc(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise DualRunGateError(f"{field}: timezone-aware ISO-8601 timestamp required")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DualRunGateError(f"{field}: invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise DualRunGateError(f"{field}: timezone offset required")
    return dt.astimezone(timezone.utc)


def _validate_t10(bundle: Mapping[str, Any], kickoff_utc: str) -> dict:
    kickoff = _aware_utc(kickoff_utc, "kickoff_utc")
    expected = kickoff - timedelta(minutes=10)
    snapshot = bundle.get("t10_snapshot") or {}
    captured = _aware_utc(snapshot.get("captured_at"), "t10_snapshot.captured_at")
    if captured != expected:
        raise DualRunGateError("exact stadium-local T-10 capture is missing or mistimed")
    snapshot_id = str(snapshot.get("snapshot_id", "")).strip()
    timezone_name = str(snapshot.get("stadium_timezone", "")).strip()
    if not snapshot_id or not timezone_name:
        raise DualRunGateError("T-10 snapshot requires snapshot_id and stadium_timezone")
    try:
        stadium_zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DualRunGateError("T-10 stadium_timezone must be a valid IANA timezone") from exc
    local_text = snapshot.get("captured_at_local")
    local_captured = _aware_utc(local_text, "t10_snapshot.captured_at_local")
    expected_local = expected.astimezone(stadium_zone)
    if local_captured != expected or local_captured.astimezone(stadium_zone).replace(tzinfo=None) != expected_local.replace(tzinfo=None):
        raise DualRunGateError("T-10 local timestamp does not match kickoff minus exactly ten minutes in stadium timezone")
    try:
        parsed_local = datetime.fromisoformat(str(local_text).replace("Z", "+00:00"))
    except ValueError as exc:
        raise DualRunGateError("T-10 local timestamp is invalid") from exc
    if parsed_local.utcoffset() != expected_local.utcoffset():
        raise DualRunGateError("T-10 local timestamp offset does not match the stadium timezone at kickoff")
    hashes = snapshot.get("payload_sha256")
    if not isinstance(hashes, list) or not hashes or any(not HASH_RE.fullmatch(str(x)) for x in hashes):
        raise DualRunGateError("T-10 snapshot must retain raw payload SHA-256 values")
    source_ids = snapshot.get("source_ids")
    ledger = bundle.get("source_ledger")
    if not isinstance(source_ids, list) or not source_ids or len(source_ids) != len(set(source_ids)):
        raise DualRunGateError("T-10 snapshot must bind one or more unique source IDs")
    source_map = {str(x.get("source_id")): x for x in ledger if isinstance(x, Mapping)}
    if not set(source_ids).issubset(source_map):
        raise DualRunGateError("T-10 snapshot references a source absent from its source ledger")
    expected_hashes = sorted({str(source_map[sid].get("payload_sha256", "")) for sid in source_ids})
    if sorted(set(hashes)) != expected_hashes:
        raise DualRunGateError("T-10 snapshot payload hashes do not match its bound source-ledger payloads")
    return {"snapshot_id": snapshot_id, "captured_at": captured.isoformat(),
            "captured_at_local": str(local_text), "stadium_timezone": timezone_name,
            "payload_sha256": sorted(set(hashes))}


def _t10_status(bundle: Mapping[str, Any], kickoff_utc: str) -> dict:
    """T-10 is a qualification signal, not a global execution kill-switch.

    A missing or invalid exact snapshot downgrades the run to PARTIAL. All other
    evidence still has to be pre-kickoff and independently validated; this does
    not permit post-kickoff leakage or allow a partial run to claim T-10.
    """
    try:
        return {"status": "VERIFIED_EXACT_T10", **_validate_t10(bundle, kickoff_utc)}
    except DualRunGateError as exc:
        return {"status": "PARTIAL_T10_UNAVAILABLE", "reason": str(exc)}


def _validate_bundle(bundle: Mapping[str, Any], label: str, kickoff_utc: str) -> dict:
    if not isinstance(bundle, Mapping):
        raise DualRunGateError(f"{label}: acquisition adapter returned no evidence bundle")
    acquisition_id = str(bundle.get("acquisition_id", "")).strip()
    if not acquisition_id:
        raise DualRunGateError(f"{label}: acquisition_id missing")
    sources = bundle.get("source_ledger")
    if not isinstance(sources, list) or not sources:
        raise DualRunGateError(f"{label}: source ledger missing")
    source_ids = set()
    source_hashes = set()
    kickoff = _aware_utc(kickoff_utc, "kickoff_utc")
    cutoff = kickoff - timedelta(minutes=10)
    for source in sources:
        if not isinstance(source, Mapping):
            raise DualRunGateError(f"{label}: malformed source ledger entry")
        source_id = str(source.get("source_id", "")).strip()
        url = str(source.get("url", "")).strip()
        provider = str(source.get("provider", "")).strip()
        scope = str(source.get("scope", "")).strip()
        if not source_id or not provider or not scope:
            raise DualRunGateError(f"{label}: source ledger requires source_id, provider and scope")
        parsed_url = urlsplit(url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise DualRunGateError(f"{label}: source ledger URL must be an absolute HTTP(S) URL")
        retrieved = _aware_utc(source.get("retrieved_at_utc"), f"{label}.source.retrieved_at_utc")
        if retrieved > cutoff:
            raise DualRunGateError(f"{label}: source retrieval occurred after the T-10 eligibility cutoff")
        digest = str(source.get("payload_sha256", ""))
        if not HASH_RE.fullmatch(digest):
            raise DualRunGateError(f"{label}: each source must retain its raw payload SHA-256")
        source_ids.add(source_id)
        source_hashes.add(digest)
    if not source_ids:
        raise DualRunGateError(f"{label}: source ledger contains no source IDs")
    raw_hashes = bundle.get("raw_payload_sha256")
    if not isinstance(raw_hashes, list) or not raw_hashes or any(not HASH_RE.fullmatch(str(x)) for x in raw_hashes):
        raise DualRunGateError(f"{label}: raw provider payload hashes missing or malformed")
    if set(raw_hashes) != source_hashes:
        raise DualRunGateError(f"{label}: raw payload hashes do not exactly match the source ledger")
    record_ids = bundle.get("evidence_record_ids")
    if not isinstance(record_ids, list) or not record_ids or any(not str(x).strip() for x in record_ids):
        raise DualRunGateError(f"{label}: independently reconstructed evidence_record_ids are required")
    if len(record_ids) != len(set(record_ids)):
        raise DualRunGateError(f"{label}: duplicate evidence record IDs")
    t10 = _t10_status(bundle, kickoff_utc)
    return {"acquisition_id": acquisition_id, "source_ids": sorted(source_ids),
            "raw_payload_sha256": sorted(set(raw_hashes)), "evidence_record_ids": sorted(set(record_ids)),
            "t10": t10}

def _sample_gate(bundle: Mapping[str, Any], label: str, kickoff_utc: str) -> dict:
    samples = bundle.get("samples") or {}
    required = (("home_recent", "home"), ("away_recent", "away")) if label == "RUN1" else (
        ("home_team_home", "home"), ("away_team_away", "away"))
    source_ids = {str(x.get("source_id", "")).strip() for x in bundle.get("source_ledger", [])
                  if isinstance(x, Mapping)}
    evidence_ids = {str(x).strip() for x in bundle.get("evidence_record_ids", [])}
    kickoff = _aware_utc(kickoff_utc, f"{label}.kickoff_utc")
    out = {}
    cutoff = kickoff - timedelta(minutes=10)
    for key, expected_side in required:
        rows = samples.get(key)
        if not isinstance(rows, list) or not rows:
            raise DualRunGateError(
                f"{label}: {key} has zero verified matches; status must remain UNKNOWN and no forecast may be fabricated"
            )
        if any(not isinstance(x, Mapping) for x in rows):
            raise DualRunGateError(f"{label}: {key} contains a malformed match record")
        ids = [str(x.get("match_id", "")).strip() for x in rows]
        if any(not x for x in ids) or len(set(ids)) != len(ids):
            raise DualRunGateError(f"{label}: {key} match IDs must all be present and distinct")
        match_times = []
        for row in rows:
            source_id = str(row.get("source_id", "")).strip()
            record_id = str(row.get("evidence_record_id", "")).strip()
            if not source_id or source_id not in source_ids or not record_id or record_id not in evidence_ids:
                raise DualRunGateError(f"{label}: {key} match lacks source/evidence-record lineage")
            if not row.get("opponent") or row.get("result") not in {"W", "D", "L"} or row.get("finished") is not True:
                raise DualRunGateError(f"{label}: {key} match requires opponent, W/D/L result and finished=true")
            match_time = _aware_utc(row.get("match_utc"), f"{label}.{key}.match_utc")
            if match_time >= cutoff:
                raise DualRunGateError(f"{label}: {key} contains a match at/after the T-10 eligibility cutoff")
            match_times.append(match_time)
            venue = str(row.get("venue", "")).lower()
            if label == "RUN2L" and venue != expected_side:
                raise DualRunGateError(f"RUN2L: {key} contains a match at the wrong venue")
        if match_times != sorted(match_times, reverse=True):
            raise DualRunGateError(f"{label}: {key} must be ordered newest-first to prove the five most recent matches")
        out[key] = sorted(ids)
    return out

def _validate_analysis(analysis: Mapping[str, Any], label: str, sample_ids: Mapping[str, list[str]]) -> dict:
    if not isinstance(analysis, Mapping) or not analysis.get("analysis_id"):
        raise DualRunGateError(f"{label}: five-match analysis artifact missing")
    used = set(str(x) for x in analysis.get("used_match_ids", []))
    required_ids = {x for group in sample_ids.values() for x in group}
    if not required_ids.issubset(used):
        raise DualRunGateError(f"{label}: analysis did not consume every verified sample record")
    feature_ids = [str(x) for x in analysis.get("derived_feature_ids", [])]
    if not feature_ids or len(feature_ids) != len(set(feature_ids)):
        raise DualRunGateError(f"{label}: unique derived_feature_ids required")
    return {"analysis_id": str(analysis["analysis_id"]), "derived_feature_ids": feature_ids,
            "used_match_ids": sorted(used)}


def _validate_behavioral_transform(feature: Mapping[str, Any], parameter: Mapping[str, Any],
                                   source_ledger: list[Mapping[str, Any]]) -> dict:
    """Require a validated chronological coefficient before behavior can alter a forecast."""
    transform = parameter.get("behavior_transform")
    if not isinstance(transform, Mapping):
        raise DualRunGateError("RUN2L: descriptive behavior metrics cannot be used as forecast effects without a validated coefficient")
    required = ("coefficient_id", "coefficient_value", "training_cutoff_utc",
                "holdout_start_utc", "holdout_end_utc", "n_train", "n_holdout",
                "baseline_brier", "candidate_brier", "baseline_log_loss",
                "candidate_log_loss", "minimum_improvement", "target_definition",
                "validation_model_version", "calibration_source_id",
                "calibration_artifact_sha256")
    if any(k not in transform or transform[k] in (None, "") for k in required):
        raise DualRunGateError("RUN2L: behavioral coefficient validation record is incomplete")
    coefficient = transform["coefficient_value"]
    if isinstance(coefficient, bool) or not isinstance(coefficient, (int, float)) or not math.isfinite(float(coefficient)):
        raise DualRunGateError("RUN2L: behavioral coefficient must be finite numeric")
    if not isinstance(transform["n_train"], int) or transform["n_train"] < 1 or not isinstance(transform["n_holdout"], int) or transform["n_holdout"] < 1:
        raise DualRunGateError("RUN2L: coefficient training and chronological holdout sample sizes must be positive")
    cutoff = _aware_utc(transform["training_cutoff_utc"], "behavior_transform.training_cutoff_utc")
    holdout_start = _aware_utc(transform["holdout_start_utc"], "behavior_transform.holdout_start_utc")
    holdout_end = _aware_utc(transform["holdout_end_utc"], "behavior_transform.holdout_end_utc")
    if holdout_start <= cutoff or holdout_end < holdout_start:
        raise DualRunGateError("RUN2L: coefficient holdout must be strictly chronological after training cutoff")
    metrics = {}
    for key in ("baseline_brier", "candidate_brier", "baseline_log_loss", "candidate_log_loss", "minimum_improvement"):
        value = transform[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) < 0:
            raise DualRunGateError(f"RUN2L: invalid calibration metric {key}")
        metrics[key] = float(value)
    if metrics["baseline_brier"] - metrics["candidate_brier"] < metrics["minimum_improvement"]:
        raise DualRunGateError("RUN2L: behavioral coefficient did not meet the declared Brier improvement threshold")
    if metrics["baseline_log_loss"] - metrics["candidate_log_loss"] < metrics["minimum_improvement"]:
        raise DualRunGateError("RUN2L: behavioral coefficient did not meet the declared Log Loss improvement threshold")
    if not str(transform["target_definition"]).strip() or not str(transform["validation_model_version"]).strip():
        raise DualRunGateError("RUN2L: calibration target and model version must be explicit")
    expected = float(feature["value"]) * float(coefficient)
    actual = parameter.get("value")
    if isinstance(actual, bool) or not isinstance(actual, (int, float)) or not math.isfinite(float(actual)):
        raise DualRunGateError("RUN2L: transformed behavioral parameter must be finite numeric")
    if not math.isclose(float(actual), expected, rel_tol=1e-10, abs_tol=1e-12):
        raise DualRunGateError("RUN2L: transformed parameter does not equal feature value times validated coefficient")
    if parameter.get("coefficient_id") != transform["coefficient_id"]:
        raise DualRunGateError("RUN2L: parameter coefficient ID differs from its validation record")
    calibration_source_id = str(transform["calibration_source_id"])
    calibration_digest = str(transform["calibration_artifact_sha256"])
    calibration_sources = [x for x in source_ledger if x.get("source_id") == calibration_source_id]
    if len(calibration_sources) != 1 or calibration_sources[0].get("payload_sha256") != calibration_digest:
        raise DualRunGateError("RUN2L: calibration artifact is not traceable to the Run2-L source ledger")
    if "calibration" not in str(calibration_sources[0].get("scope", "")).lower():
        raise DualRunGateError("RUN2L: calibration source ledger scope is not explicitly identified")
    if calibration_source_id not in set(parameter.get("source_ids", [])):
        raise DualRunGateError("RUN2L: transformed behavioral parameter lost calibration source lineage")
    return {"coefficient_id": str(transform["coefficient_id"]),
            "calibration_source_id": calibration_source_id,
            "calibration_artifact_sha256": calibration_digest, "coefficient_value": float(coefficient),
            "transformed_value": float(actual), "training_cutoff_utc": cutoff.isoformat(),
            "holdout_start_utc": holdout_start.isoformat(), "holdout_end_utc": holdout_end.isoformat(),
            "n_train": transform["n_train"], "n_holdout": transform["n_holdout"],
            "baseline_brier": metrics["baseline_brier"], "candidate_brier": metrics["candidate_brier"],
            "baseline_log_loss": metrics["baseline_log_loss"], "candidate_log_loss": metrics["candidate_log_loss"],
            "minimum_improvement": metrics["minimum_improvement"]}


def _contains_behavior_binding(node: Any, feature_id: str, parameter_id: str,
                               value: float, coefficient_id: str) -> bool:
    if isinstance(node, Mapping):
        if (node.get("feature_id") == feature_id and node.get("parameter_id") == parameter_id
                and node.get("coefficient_id") == coefficient_id
                and isinstance(node.get("value"), (int, float)) and not isinstance(node.get("value"), bool)
                and math.isclose(float(node["value"]), float(value), rel_tol=1e-10, abs_tol=1e-12)):
            return True
        return any(_contains_behavior_binding(v, feature_id, parameter_id, value, coefficient_id)
                   for v in node.values())
    if isinstance(node, (list, tuple)):
        return any(_contains_behavior_binding(v, feature_id, parameter_id, value, coefficient_id) for v in node)
    return False


def _validate_tactical_consumption(payload: Mapping[str, Any], tactical: Mapping[str, Any],
                                  bundle: Mapping[str, Any], label: str) -> dict:
    """Prove each calibrated tactical feature reaches a named numerical engine input.

    Descriptive features without a validated coefficient remain visible but are not
    forecast effects. Their presence downgrades release qualification rather than
    silently changing probabilities with invented weights.
    """
    features = tactical.get("features", []) if isinstance(tactical, Mapping) else []
    if not isinstance(features, list):
        raise DualRunGateError(f"{label}: malformed tactical feature list")
    params = payload.get("parameter_lineage", []) if isinstance(payload, Mapping) else []
    consumed, missing = [], []
    for feature in features:
        fid = str(feature.get("feature_id", "")).strip()
        if not fid:
            raise DualRunGateError(f"{label}: tactical feature ID missing")
        matches = [p for p in params if isinstance(p, Mapping) and p.get("feature_id") == fid]
        if not matches:
            missing.append(fid)
            continue
        if len(matches) != 1:
            raise DualRunGateError(f"{label}: tactical feature must map to exactly one parameter")
        parameter = matches[0]
        consumer = str(parameter.get("consumer", ""))
        if consumer not in ENGINES:
            raise DualRunGateError(f"{label}: tactical parameter has an unknown numerical consumer")
        audit = _validate_behavioral_transform(feature, parameter, bundle.get("source_ledger", []))
        engine_input = payload["engines"][consumer]["input"]
        if not _contains_behavior_binding(engine_input, fid, parameter["parameter_id"],
                                          audit["transformed_value"], audit["coefficient_id"]):
            raise DualRunGateError(f"{label}: tactical effect is not present in the actual {consumer} input")
        if not set(feature.get("evidence_record_ids", [])).issubset(set(parameter.get("evidence_record_ids", []))):
            raise DualRunGateError(f"{label}: tactical parameter lost match evidence lineage")
        if not set(feature.get("source_ids", [])).issubset(set(parameter.get("source_ids", []))):
            raise DualRunGateError(f"{label}: tactical parameter lost source lineage")
        consumed.append(fid)
    return {"derived_feature_ids": [str(x.get("feature_id")) for x in features],
            "consumed_feature_ids": consumed, "unconsumed_feature_ids": missing,
            "status": "ALL_TACTICAL_FEATURES_NUMERICALLY_CONSUMED" if features and not missing else
                      ("NO_TACTICAL_FEATURES_AVAILABLE" if not features else "PARTIAL_TACTICAL_FEATURE_CONSUMPTION")}


def _validate_payload(payload: Mapping[str, Any], label: str, allowed_evidence_ids: set[str]) -> tuple[str, list[str], str]:
    if not isinstance(payload, Mapping):
        raise DualRunGateError(f"{label}: simulation payload missing")
    if payload.get("match_scope") != "90_MINUTES_PLUS_STOPPAGE":
        raise DualRunGateError(f"{label}: forecast scope must be 90 minutes plus stoppage time only")
    if set((payload.get("engines") or {}).keys()) != set(ENGINES):
        raise DualRunGateError(f"{label}: all four required engine payloads must be present")
    for engine in ENGINES:
        item = payload["engines"][engine]
        if not isinstance(item, Mapping) or not item.get("input") or not item.get("consumer"):
            raise DualRunGateError(f"{label}: {engine} requires input and named consumer")
    mc = payload.get("monte_carlo") or {}
    if not isinstance(mc.get("samples"), int) or mc["samples"] < 1:
        raise DualRunGateError(f"{label}: Monte Carlo sample count missing")
    if not isinstance(mc.get("seed"), int):
        raise DualRunGateError(f"{label}: independent Monte Carlo seed missing")
    params = payload.get("parameter_lineage")
    if not isinstance(params, list) or not params:
        raise DualRunGateError(f"{label}: numeric parameter lineage missing")
    parameter_ids = []
    for row in params:
        if not isinstance(row, Mapping) or not row.get("parameter_id") or not row.get("method") or not row.get("consumer"):
            raise DualRunGateError(f"{label}: parameter INPUT/METHOD/CONSUMER lineage incomplete")
        if row.get("evidence_status") not in {"REAL", "VERIFIED_DERIVED", "ESTIMATED_VALID"}:
            raise DualRunGateError(f"{label}: UNKNOWN/unvalidated parameter cannot enter simulation")
        if row.get("evidence_status") == "ESTIMATED_VALID":
            sample_size = row.get("sample_size")
            uncertainty = str(row.get("uncertainty", "")).strip()
            if not isinstance(sample_size, int) or sample_size < 1 or not uncertainty:
                raise DualRunGateError(f"{label}: estimated parameters require positive sample_size and explicit uncertainty")
        value = row.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise DualRunGateError(f"{label}: parameter value must be finite numeric")
        evidence_ids = row.get("evidence_record_ids")
        if not isinstance(evidence_ids, list) or not evidence_ids or not set(evidence_ids).issubset(allowed_evidence_ids):
            raise DualRunGateError(f"{label}: parameter evidence IDs must resolve to this run's own evidence records")
        parameter_ids.append(str(row["parameter_id"]))
    if len(parameter_ids) != len(set(parameter_ids)):
        raise DualRunGateError(f"{label}: duplicate parameter IDs")
    model_version = str(payload.get("model_version", "")).strip()
    if not model_version:
        raise DualRunGateError(f"{label}: model_version missing")
    return canonical_sha256(payload), parameter_ids, model_version


def _verify_server_ack(ack: Mapping[str, Any], label: str, payload_hash: str, model_version: str, input_manifest_hash: str) -> tuple[str, dict]:
    if not isinstance(ack, Mapping):
        raise DualRunGateError(f"{label}: simulation server returned no acknowledgement")
    run_id = str(ack.get("server_run_id", "")).strip()
    if not run_id or ack.get("status") != "COMPLETED" or ack.get("consumed") is not True:        raise DualRunGateError(f"{label}: server did not prove completed payload consumption")
    if ack.get("payload_sha256") != payload_hash or ack.get("consumed_payload_sha256") != payload_hash:
        raise DualRunGateError(f"{label}: server-consumed payload hash mismatch")
    if ack.get("model_version") != model_version or not ack.get("output_artifact_id"):
        raise DualRunGateError(f"{label}: server model version/output artifact missing or mismatched")
    if ack.get("input_manifest_sha256") != input_manifest_hash:
        raise DualRunGateError(f"{label}: server did not acknowledge the exact accepted input manifest")
    probs = ack.get("probabilities")
    if not isinstance(probs, Mapping) or set(probs) != set(CLASSES):
        raise DualRunGateError(f"{label}: server output must contain full 1/X/2 vector")
    vals = [float(probs[k]) for k in CLASSES]
    if any(not math.isfinite(x) or x < 0 or x > 1 for x in vals) or abs(sum(vals) - 1.0) > 1e-8:
        raise DualRunGateError(f"{label}: server 1/X/2 vector is invalid or not normalized")
    return run_id, {k: float(probs[k]) for k in CLASSES}


def _validate_probability_vector(vector: Mapping[str, float], label: str) -> dict[str, float]:
    if not isinstance(vector, Mapping) or set(vector) != set(CLASSES):
        raise DualRunGateError(f"{label}: complete 1/X/2 probability vector required")
    values = {k: float(vector[k]) for k in CLASSES}
    if any(not math.isfinite(v) or v < 0 or v > 1 for v in values.values()):
        raise DualRunGateError(f"{label}: probabilities must be finite and in [0,1]")
    if abs(sum(values.values()) - 1.0) > 1e-8:
        raise DualRunGateError(f"{label}: probability vector must sum to one")
    return values


def _select_run1_class(vector: Mapping[str, float], draw_preference_band: float = 0.03) -> str:
    """Run1: largest class probability, with the contract's <=3pp draw preference."""
    values = _validate_probability_vector(vector, "RUN1")
    if max(values.values()) - min(values.values()) <= draw_preference_band:
        return "X"
    return max(CLASSES, key=lambda k: values[k])


def _select_run2l_survivor(vector: Mapping[str, float], removed_class: str = "1") -> tuple[str, dict]:
    """Run2-L complementary output: hard-zero the home-win class, then compare X vs 2.

    Run2-L first validates and preserves its complete, independently produced 1/X/2
    vector. For the complementary selection only, class "1" (home-team win) is
    removed unconditionally; the remaining X and 2 probabilities are normalized
    over their surviving mass and compared. The argument is retained for API
    compatibility but any value other than "1" is rejected to prevent a caller
    from silently changing the contract's complementary-output rule.
    """
    if removed_class != "1":
        raise DualRunGateError("RUN2L: complementary output must hard-zero home-win class '1'")
    values = _validate_probability_vector(vector, "RUN2L pre-Hard-Zero")
    retained = ["X", "2"]
    surviving_mass = values["X"] + values["2"]
    if surviving_mass <= 0:
        raise DualRunGateError("RUN2L: no surviving X/2 probability mass after removing home win")
    conditional = {"1": 0.0, "X": values["X"] / surviving_mass, "2": values["2"] / surviving_mass}
    # Deterministic tie-break: draw, without altering either probability.
    selected = "X" if conditional["X"] >= conditional["2"] else "2"
    runner_up = "2" if selected == "X" else "X"
    audit = {
        "removed_run1_class": "1",
        "removed_home_win_class": "1",
        "retained_classes": retained,
        "pre_hard_zero_probabilities": values,
        "surviving_mass_before_normalization": surviving_mass,
        "conditional_probabilities": conditional,
        "selected_class": selected,
        "runner_up_class": runner_up,
        "selection_margin_percentage_points": round((conditional[selected] - conditional[runner_up]) * 100.0, 10),
        "selection_basis": "MAXIMUM_INDEPENDENT_RUN2L_CONDITIONAL_X_VS_2_AFTER_HOME_WIN_HARD_ZERO",
        "automatic_opposite_selection": False,
        "run2l_full_vector_preserved": True,
    }
    return selected, {"conditional": conditional, "audit": audit}


def execute_dual_run_pipeline(
    *,
    fixture: Mapping[str, Any],
    acquire: Callable[[str, Mapping[str, Any]], Mapping[str, Any]],
    analyze: Callable[[str, Mapping[str, Any], Mapping[str, list[str]]], Mapping[str, Any]],
    build_payload: Callable[[str, Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]],
    simulate_on_server: Callable[[str, Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]],
    postmortem: Callable[[RunArtifact, Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]],
) -> dict:
    """Enforce Run1 then frozen post-mortem then independently rebuilt Run2-L.

    The adapters are intentionally explicit dependencies. If real acquisition,
    feature building or server-side consumption is unavailable, execution fails
    closed instead of silently falling back to caller-precomputed probabilities.
    """
    home = str(fixture.get("home", "")).strip()
    away = str(fixture.get("away", "")).strip()
    kickoff = str(fixture.get("kickoff_utc", "")).strip()
    if not home or not away or home.casefold() == away.casefold():
        raise DualRunGateError("fixture requires distinct home and away teams")
    _aware_utc(kickoff, "fixture.kickoff_utc")
    events = []

    # Run1: acquisition -> available-sample analysis (target 5) -> engineering -> server simulation.
    r1_bundle = acquire("RUN1", fixture)
    r1_meta = _validate_bundle(r1_bundle, "RUN1", kickoff)
    r1_samples = _sample_gate(r1_bundle, "RUN1", kickoff)
    events.append("RUN1_ACQUIRED")
    r1_analysis = dict(analyze("RUN1", r1_bundle, r1_samples))
    r1_tactical = build_tactical_features("RUN1", r1_bundle.get("samples") or {})
    r1_analysis["tactical_analysis"] = r1_tactical
    r1_analysis["derived_feature_ids"] = list(r1_analysis.get("derived_feature_ids", [])) + [
        str(x["feature_id"]) for x in r1_tactical.get("features", [])
    ]
    r1_analysis_meta = _validate_analysis(r1_analysis, "RUN1", r1_samples)
    events.append("RUN1_AVAILABLE_SAMPLE_ANALYSIS")
    r1_payload = build_payload("RUN1", r1_bundle, r1_analysis)
    r1_hash, r1_params, r1_model = _validate_payload(r1_payload, "RUN1", set(r1_meta["evidence_record_ids"]))
    r1_tactical_consumption = _validate_tactical_consumption(r1_payload, r1_tactical, r1_bundle, "RUN1")
    r1_input_manifest = {"run_label": "RUN1", "fixture": dict(fixture), "acquisition": r1_meta,
                         "analysis": r1_analysis_meta, "payload_sha256": r1_hash}
    r1_manifest_hash = canonical_sha256(r1_input_manifest)
    events.append("RUN1_ENGINEERING_AND_MONTE_CARLO_PAYLOAD_BUILT")
    r1_ack = simulate_on_server("RUN1", r1_payload, r1_input_manifest)
    r1_server_id, r1_probs = _verify_server_ack(r1_ack, "RUN1", r1_hash, r1_model, r1_manifest_hash)
    r1_class = _select_run1_class(r1_probs)
    r1_artifact = RunArtifact("RUN1", r1_meta["acquisition_id"], r1_analysis_meta["analysis_id"],
                              tuple(r1_params), r1_hash, r1_server_id, r1_model, r1_probs)
    freeze = {"selected_class": r1_class, "payload_sha256": r1_hash,
              "server_run_id": r1_server_id, "model_version": r1_model,
              "acquisition_id": r1_meta["acquisition_id"],
              "analysis_id": r1_analysis_meta["analysis_id"],
              "source_ids": r1_meta["source_ids"], "raw_payload_sha256": r1_meta["raw_payload_sha256"]}
    events.append("RUN1_FROZEN")

    # The failure analysis must be completed before the second acquisition starts.
    pm = postmortem(r1_artifact, r1_ack, r1_bundle)
    if not isinstance(pm, Mapping) or not pm.get("postmortem_id") or not isinstance(pm.get("hypotheses"), list):
        raise DualRunGateError("Run1 failure/post-mortem artifact must precede Run2-L acquisition")
    required_hypotheses = {"scoring_pathways", "conceding_pathways", "opponent_response",
                           "lineups_availability", "player_roles_minutes", "home_away_context",
                           "score_state_transitions", "set_pieces", "keeper_finishing_variance",
                           "source_conflicts", "model_uncertainty"}
    observed_hypotheses = {str(x.get("domain")) for x in pm["hypotheses"] if isinstance(x, Mapping)}
    if not required_hypotheses.issubset(observed_hypotheses):
        raise DualRunGateError("Run1 post-mortem must review every required failure domain; use UNKNOWN where evidence is absent")
    if any(x.get("status") not in {"EVIDENCED", "ESTIMATED", "REJECTED", "UNKNOWN"}
           for x in pm["hypotheses"] if isinstance(x, Mapping)):
        raise DualRunGateError("post-mortem hypothesis status invalid")
    events.append("RUN1_POSTMORTEM_COMPLETED")

    # Run2-L: fresh acquisition and reconstruction after Run1 freeze/post-mortem.
    r2_bundle = acquire("RUN2L", fixture)
    r2_meta = _validate_bundle(r2_bundle, "RUN2L", kickoff)
    if r2_meta["acquisition_id"] == r1_meta["acquisition_id"]:
        raise DualRunGateError("Run2-L must have a fresh acquisition ID")
    r2_samples = _sample_gate(r2_bundle, "RUN2L", kickoff)
    events.append("RUN2L_ACQUIRED_AFTER_POSTMORTEM")
    r2_analysis = analyze("RUN2L", r2_bundle, r2_samples)
    # Mandatory venue-specific behavioral extraction is performed inside the
    # orchestrator, not left as an optional caller description.
    r2_behavior = build_run2l_behavior_features(
        (r2_bundle.get("samples") or {}).get("home_team_home", []),
        (r2_bundle.get("samples") or {}).get("away_team_away", []),
    )
    r2_analysis = dict(r2_analysis)
    r2_analysis["behavioral_analysis"] = r2_behavior
    r2_tactical = build_tactical_features("RUN2L", r2_bundle.get("samples") or {})
    r2_analysis["tactical_analysis"] = r2_tactical
    existing_feature_ids = list(r2_analysis.get("derived_feature_ids", []))
    behavioral_feature_ids = [str(x["feature_id"]) for x in r2_behavior.get("features", [])]
    tactical_feature_ids = [str(x["feature_id"]) for x in r2_tactical.get("features", [])]
    r2_analysis["derived_feature_ids"] = existing_feature_ids + behavioral_feature_ids + tactical_feature_ids
    r2_analysis_meta = _validate_analysis(r2_analysis, "RUN2L", r2_samples)
    if r2_analysis_meta["analysis_id"] == r1_analysis_meta["analysis_id"]:
        raise DualRunGateError("Run2-L must have a new independent analysis ID")
    if set(r2_analysis_meta["derived_feature_ids"]) & set(r1_analysis_meta["derived_feature_ids"]):
        raise DualRunGateError("Run2-L cannot reuse Run1 derived feature IDs")
    events.append("RUN2L_INDEPENDENT_AVAILABLE_SAMPLE_ANALYSIS")
    if set(r2_meta["evidence_record_ids"]) & set(r1_meta["evidence_record_ids"]):
        raise DualRunGateError("Run2-L must independently reconstruct its evidence record IDs")
    r2_payload = build_payload("RUN2L", r2_bundle, r2_analysis)
    r2_hash, r2_params, r2_model = _validate_payload(r2_payload, "RUN2L", set(r2_meta["evidence_record_ids"]))
    r2_tactical_consumption = _validate_tactical_consumption(r2_payload, r2_tactical, r2_bundle, "RUN2L")
    # Every numeric behavioral feature must be demonstrably bound to a parameter
    # actually consumed by the server payload. Hashing alone is not consumption.
    consumed_behavior_ids = []
    parameter_rows = r2_payload.get("parameter_lineage", [])
    for feature in r2_behavior.get("features", []):
        matches = [p for p in parameter_rows if p.get("feature_id") == feature["feature_id"]]
        if len(matches) != 1:
            raise DualRunGateError(
                f"RUN2L: behavioral feature {feature['feature_id']} must map to exactly one numeric parameter"
            )
        parameter = matches[0]
        if parameter.get("consumer") != "stateful_tactical_mc":
            raise DualRunGateError("RUN2L: behavioral features must target the stateful_tactical_mc consumer")
        transform_audit = _validate_behavioral_transform(feature, parameter, r2_bundle.get("source_ledger", []))
        stateful_input = r2_payload["engines"]["stateful_tactical_mc"]["input"]
        if not _contains_behavior_binding(stateful_input, feature["feature_id"], parameter["parameter_id"],
                                          transform_audit["transformed_value"], transform_audit["coefficient_id"]):
            raise DualRunGateError("RUN2L: validated behavioral effect is absent from the actual stateful engine input")
        if not set(feature["evidence_record_ids"]).issubset(set(parameter.get("evidence_record_ids", []))):
            raise DualRunGateError("RUN2L: behavioral parameter lost its five-match evidence lineage")
        if not set(feature["source_ids"]).issubset(set(parameter.get("source_ids", []))):
            raise DualRunGateError("RUN2L: behavioral parameter lost its source-ledger lineage")
        consumed_behavior_ids.append(feature["feature_id"])
    if consumed_behavior_ids and set(consumed_behavior_ids) != set(behavioral_feature_ids):
        raise DualRunGateError("RUN2L: not all derived behavioral features were consumed")
    if set(r2_params) & set(r1_params):
        raise DualRunGateError("Run2-L cannot reuse Run1-derived numeric parameter IDs")    if r2_hash == r1_hash:
        raise DualRunGateError("Run2-L must have a separately rebuilt simulation payload")
    if r2_payload["monte_carlo"]["seed"] == r1_payload["monte_carlo"]["seed"]:
        raise DualRunGateError("Run2-L requires an independent Monte Carlo random stream")
    r2_input_manifest = {"run_label": "RUN2L", "fixture": dict(fixture), "acquisition": r2_meta,
                         "analysis": r2_analysis_meta, "postmortem_id": pm["postmortem_id"],
                         "run1_frozen_class": r1_class, "run1_payload_sha256": r1_hash,
                         "payload_sha256": r2_hash}
    r2_manifest_hash = canonical_sha256(r2_input_manifest)
    events.append("RUN2L_ENGINEERING_AND_MONTE_CARLO_PAYLOAD_BUILT")
    r2_ack = simulate_on_server("RUN2L", r2_payload, r2_input_manifest)
    r2_server_id, r2_probs = _verify_server_ack(r2_ack, "RUN2L", r2_hash, r2_model, r2_manifest_hash)
    if r2_server_id == r1_server_id:
        raise DualRunGateError("Run2-L requires a separate server execution ID")
    events.append("RUN2L_SERVER_CONSUMPTION_VERIFIED")

    # Hard-Zero occurs only after the independent full Run2-L vector is captured.
    r2_class, run2l_selection = _select_run2l_survivor(r2_probs, "1")
    conditional = run2l_selection["conditional"]
    events.append("RUN2L_PRE_HARD_ZERO_VECTOR_RECORDED")
    events.append("RUN2L_HARD_ZERO_APPLIED")
    t10_verified = (r1_meta["t10"].get("status") == "VERIFIED_EXACT_T10" and
                    r2_meta["t10"].get("status") == "VERIFIED_EXACT_T10")
    behavior_verified = r2_behavior.get("status") == "VERIFIED_DERIVED" and len(consumed_behavior_ids) == len(behavioral_feature_ids) and bool(behavioral_feature_ids)
    tactical_verified = (
        r1_tactical.get("status") == "VERIFIED_DERIVED"
        and r2_tactical.get("status") == "VERIFIED_DERIVED"
        and r1_tactical_consumption.get("status") == "ALL_TACTICAL_FEATURES_NUMERICALLY_CONSUMED"
        and r2_tactical_consumption.get("status") == "ALL_TACTICAL_FEATURES_NUMERICALLY_CONSUMED"
    )
    if t10_verified and behavior_verified and tactical_verified:
        release_status = "DUAL_RUN_SERVER_EXECUTION_VERIFIED"
    elif not tactical_verified:
        release_status = "DUAL_RUN_SERVER_EXECUTION_PARTIAL_TACTICAL_FEATURE_CONSUMPTION"
    elif not behavior_verified and not t10_verified:
        release_status = "DUAL_RUN_SERVER_EXECUTION_PARTIAL_T10_AND_BEHAVIORAL_EVIDENCE"
    elif not behavior_verified:
        release_status = "DUAL_RUN_SERVER_EXECUTION_PARTIAL_BEHAVIORAL_EVIDENCE"
    else:
        release_status = "DUAL_RUN_SERVER_EXECUTION_PARTIAL_T10_UNAVAILABLE"
    return {
        "status": release_status,
        "fixture": {"home": home, "away": away, "kickoff_utc": _aware_utc(kickoff, "kickoff_utc").isoformat(),
                    "match_scope": "90_MINUTES_PLUS_STOPPAGE"},
        "sample_quality": {
            "target_per_window": 5,
            "actual_counts": {
                "run1_home": len(r1_samples.get("home_recent", [])),
                "run1_away": len(r1_samples.get("away_recent", [])),
                "run2l_home_home": len(r2_samples.get("home_team_home", [])),
                "run2l_away_away": len(r2_samples.get("away_team_away", [])),
            },
            "status": "TARGET_MET" if all(len(v) >= 5 for v in (
                r1_samples.get("home_recent", []), r1_samples.get("away_recent", []),
                r2_samples.get("home_team_home", []), r2_samples.get("away_team_away", [])
            )) else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            "zero_sample_policy": "UNKNOWN_NO_FORECAST",
        },
        "run1": {"status": "SERVER_CONSUMPTION_VERIFIED", "probabilities": r1_probs,
                 "tactical_analysis": r1_tactical,
                 "tactical_feature_ids_derived": [str(x["feature_id"]) for x in r1_tactical.get("features", [])],
                 "tactical_forecast_effect_status": r1_tactical.get("forecast_effect_status"),
                 "tactical_consumption": r1_tactical_consumption,
                 "selected_class": r1_class, "payload_sha256": r1_hash,
                 "server_run_id": r1_server_id, "model_version": r1_model,
                 "input_manifest_sha256": r1_manifest_hash,
                 "acquisition_id": r1_meta["acquisition_id"], "analysis_id": r1_analysis_meta["analysis_id"],
                 "t10_status": r1_meta["t10"]},
        "run1_freeze": freeze,
        "run1_postmortem": dict(pm),
        "run2l": {"status": "SERVER_CONSUMPTION_VERIFIED", "pre_hard_zero_probabilities": r2_probs,
                  "conditional_probabilities": conditional, "selection_audit": run2l_selection["audit"], "selected_class": r2_class,
                  "removed_class": "1", "removed_home_win_class": "1", "complementary_selection_rule": "HARD_ZERO_HOME_WIN_THEN_COMPARE_X_VS_2", "payload_sha256": r2_hash,
                  "server_run_id": r2_server_id, "model_version": r2_model,
                  "input_manifest_sha256": r2_manifest_hash,
                  "acquisition_id": r2_meta["acquisition_id"], "analysis_id": r2_analysis_meta["analysis_id"],
                  "t10_status": r2_meta["t10"], "behavioral_analysis": r2_behavior,
                  "behavioral_feature_ids_consumed": consumed_behavior_ids,
                  "tactical_analysis": r2_tactical,
                  "tactical_feature_ids_derived": tactical_feature_ids,
                  "tactical_forecast_effect_status": r2_tactical.get("forecast_effect_status"),
                  "tactical_consumption": r2_tactical_consumption},
        "double_chance_union": [k for k in CLASSES if k in {r1_class, r2_class}],
        "audit": {"events": events, "run1_source_ids": r1_meta["source_ids"],
                  "run2l_source_ids": r2_meta["source_ids"],
                  "run1_raw_payload_sha256": r1_meta["raw_payload_sha256"],
                  "run2l_raw_payload_sha256": r2_meta["raw_payload_sha256"],
                  "shared_raw_payloads_permitted_only_with_independent_rebuild": True,
                  "server_acknowledgement_and_consumption_verified": True,
                  "run2l_behavioral_features_consumed": consumed_behavior_ids,
                  "run2l_behavioral_coverage_status": r2_behavior.get("status"),
                  "run1_tactical_coverage_status": r1_tactical.get("status"),
                  "run2l_tactical_coverage_status": r2_tactical.get("status"),
                  "run1_tactical_consumption_status": r1_tactical_consumption.get("status"),
                  "run2l_tactical_consumption_status": r2_tactical_consumption.get("status"),
                  "tactical_features_are_descriptive_until_validated_coefficients": True,
                  "t10_qualification": "VERIFIED_EXACT_T10" if t10_verified else "PARTIAL_T10_UNAVAILABLE"},
    }