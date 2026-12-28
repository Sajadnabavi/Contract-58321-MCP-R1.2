"""AMD263 ChatGPT-authored evidence package contract.

ChatGPT is the primary analyst/feature author for each run. Providers are
supplementary evidence inputs. This module validates the structured package
before it is adapted into the existing AMD263 dual-run orchestrator.

It does not invent match facts, fill UNKNOWN values, or claim engine execution.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Mapping
from urllib.parse import urlsplit

HASH_RE = re.compile(r"^[0-9a-f]{64}$")
RUNS = {"RUN1", "RUN2L"}
USABLE = {"REAL", "VERIFIED_DERIVED", "ESTIMATED"}
ALLOWED = USABLE | {"UNKNOWN"}


class AnalystPackageError(ValueError):
    """Raised when an analyst-authored evidence package is incomplete or unsafe."""


def _aware(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise AnalystPackageError(f"{label}: timezone-aware ISO-8601 timestamp required")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AnalystPackageError(f"{label}: invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise AnalystPackageError(f"{label}: timezone offset required")
    return dt.astimezone(timezone.utc)


def validate_analyst_package(package: Mapping[str, Any], expected_run: str,
                             fixture: Mapping[str, Any]) -> dict[str, Any]:
    """Validate one separately authored RUN1 or RUN2L package.

    Required sample keys:
      RUN1: home_recent, away_recent (>=5 each, all venues)
      RUN2L: home_team_home, away_team_away (>=5 each, venue-specific)
    """
    if expected_run not in RUNS:
        raise AnalystPackageError("expected_run must be RUN1 or RUN2L")
    if not isinstance(package, Mapping):
        raise AnalystPackageError("package must be an object")
    if package.get("contract") != "58321" or package.get("producer") != "CHATGPT_ANALYST":
        raise AnalystPackageError("package must identify Contract 58321 and CHATGPT_ANALYST producer")
    if package.get("run_label") != expected_run:
        raise AnalystPackageError("package run_label does not match the requested independent run")
    for key in ("package_id", "acquisition_id", "analysis_id"):
        if not isinstance(package.get(key), str) or not package[key].strip():
            raise AnalystPackageError(f"{key} is required")
    if package.get("fixture") != dict(fixture):
        raise AnalystPackageError("package fixture does not exactly match the requested fixture")
    kickoff = _aware(fixture.get("kickoff_utc"), "fixture.kickoff_utc")
    cutoff = kickoff.timestamp() - 600

    ledger = package.get("source_ledger")
    if not isinstance(ledger, list) or not ledger:
        raise AnalystPackageError("source_ledger must be a non-empty list")
    source_ids: set[str] = set()
    hashes: set[str] = set()
    for source in ledger:
        if not isinstance(source, Mapping):
            raise AnalystPackageError("source ledger entries must be objects")
        sid = str(source.get("source_id", "")).strip()
        url = str(source.get("url", "")).strip()
        if not sid or sid in source_ids:
            raise AnalystPackageError("source_id values must be non-empty and unique")
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise AnalystPackageError(f"{sid}: absolute HTTP(S) source URL required")
        host = (parsed.hostname or "").lower()
        if (host.endswith((".example", ".invalid", ".test")) or
                host in {"example.com", "example.org", "example.net", "localhost"}):
            raise AnalystPackageError(f"{sid}: reserved/example host cannot authenticate match evidence")
        retrieved = _aware(source.get("retrieved_at_utc"), f"{sid}.retrieved_at_utc")
        published = _aware(source.get("published_at_utc"), f"{sid}.published_at_utc")
        if retrieved.timestamp() > cutoff or published.timestamp() > cutoff:
            raise AnalystPackageError(f"{sid}: source retrieval/publication is after T-10 eligibility cutoff")
        for field in ("provider", "identity", "definition", "unit"):
            if not str(source.get(field, "")).strip():
                raise AnalystPackageError(f"{sid}: {field} is required for source identity and definition")
        digest = str(source.get("payload_sha256", ""))
        if not HASH_RE.fullmatch(digest):
            raise AnalystPackageError(f"{sid}: raw payload SHA-256 required")
        source_ids.add(sid)
        hashes.add(digest)

    raw_hashes = package.get("raw_payload_sha256")
    if not isinstance(raw_hashes, list) or set(raw_hashes) != hashes:
        raise AnalystPackageError("raw_payload_sha256 must exactly match the source ledger hashes")
    evidence_ids = package.get("evidence_record_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids or len(evidence_ids) != len(set(evidence_ids)):
        raise AnalystPackageError("unique evidence_record_ids are required")
    evidence_set = set(evidence_ids)

    samples = package.get("samples")
    required = (("home_recent", "away_recent") if expected_run == "RUN1"
                else ("home_team_home", "away_team_away"))
    if not isinstance(samples, Mapping):
        raise AnalystPackageError("samples object is required")
    used_match_ids: set[str] = set()
    normalized_samples: dict[str, list[dict[str, Any]]] = {}
    for key in required:
        rows = samples.get(key)
        if not isinstance(rows, list) or not rows:
            raise AnalystPackageError(
                f"{key} has zero verified matches; keep the window UNKNOWN and do not fabricate a package"
            )
        seen: set[str] = set()
        normalized: list[dict[str, Any]] = []
        previous: datetime | None = None
        for row in rows:
            if not isinstance(row, Mapping):
                raise AnalystPackageError(f"{key} contains a malformed match")
            match_id = str(row.get("match_id", "")).strip()
            if not match_id or match_id in seen:
                raise AnalystPackageError(f"{key}: distinct match_id values required")
            seen.add(match_id)
            source_id = str(row.get("source_id", "")).strip()
            record_id = str(row.get("evidence_record_id", "")).strip()
            if source_id not in source_ids or record_id not in evidence_set:
                raise AnalystPackageError(f"{key}:{match_id}: source/evidence lineage missing")
            match_time = _aware(row.get("match_utc"), f"{key}:{match_id}.match_utc")
            if match_time.timestamp() >= cutoff:
                raise AnalystPackageError(f"{key}:{match_id}: match is not eligible before T-10")
            if previous is not None and match_time >= previous:
                raise AnalystPackageError(f"{key} must be newest-first with strictly descending dates")
            previous = match_time
            if row.get("finished") is not True:
                raise AnalystPackageError(f"{key}:{match_id}: finished=true required")
            if not str(row.get("opponent", "")).strip() or row.get("result") not in {"W", "D", "L"}:
                raise AnalystPackageError(f"{key}:{match_id}: opponent and W/D/L result are required")
            if row.get("venue") not in {"home", "away"}:
                raise AnalystPackageError(f"{key}:{match_id}: venue must be home or away")
            if expected_run == "RUN2L":
                required_venue = "home" if key == "home_team_home" else "away"
                if row.get("venue") != required_venue:
                    raise AnalystPackageError(f"{key}:{match_id}: expected {required_venue} venue")
            normalized.append(dict(row))
            used_match_ids.add(match_id)
        normalized_samples[key] = normalized

    analysis = package.get("analysis")
    if not isinstance(analysis, Mapping):
        raise AnalystPackageError("analysis object is required")
    analysis_used = set(analysis.get("used_match_ids", []))
    if not used_match_ids.issubset(analysis_used):
        raise AnalystPackageError("analysis must explicitly consume every supplied required match")
    feature_ids = analysis.get("derived_feature_ids")
    if not isinstance(feature_ids, list) or not feature_ids or len(feature_ids) != len(set(feature_ids)):
        raise AnalystPackageError("unique derived_feature_ids are required")

    parameters = package.get("parameters")
    if not isinstance(parameters, list) or not parameters:
        raise AnalystPackageError("parameters must be a non-empty list")
    parameter_ids: set[str] = set()
    for parameter in parameters:
        if not isinstance(parameter, Mapping):
            raise AnalystPackageError("parameter entries must be objects")
        pid = str(parameter.get("parameter_id", "")).strip()
        status = parameter.get("status")
        if not pid or pid in parameter_ids or status not in ALLOWED:
            raise AnalystPackageError("each parameter requires a unique ID and valid evidence status")
        parameter_ids.add(pid)
        consumption = parameter.get("consumption")
        if consumption not in {"ENGINE_INPUT", "DESCRIPTIVE_ONLY", "UNKNOWN"}:
            raise AnalystPackageError(f"{pid}: explicit consumption classification is required")
        if status == "UNKNOWN":
            if parameter.get("value") is not None or consumption != "UNKNOWN" or parameter.get("engine_bindings"):
                raise AnalystPackageError(f"{pid}: UNKNOWN must be null, unconsumed and never zero-filled")
            continue
        value = parameter.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise AnalystPackageError(f"{pid}: evidence-backed parameter must have a finite numeric value")
        if not parameter.get("method") or parameter.get("uncertainty") in (None, "", [], {}):
            raise AnalystPackageError(f"{pid}: method and uncertainty are mandatory")
        uncertainty = parameter.get("uncertainty")
        if not (isinstance(uncertainty, (int, float, dict, list, str)) and
                (not isinstance(uncertainty, (int, float)) or
                 (not isinstance(uncertainty, bool) and math.isfinite(float(uncertainty)) and float(uncertainty) >= 0))):
            raise AnalystPackageError(f"{pid}: uncertainty must be finite non-negative numeric or structured")
        if not isinstance(parameter.get("sample_size"), int) or parameter["sample_size"] < 1:
            raise AnalystPackageError(f"{pid}: positive sample_size required")
        refs = parameter.get("evidence_record_ids")
        if not isinstance(refs, list) or not refs or not set(refs).issubset(evidence_set):
            raise AnalystPackageError(f"{pid}: parameter evidence_record_ids must resolve to package records")
        if parameter.get("feature_id") not in feature_ids:
            raise AnalystPackageError(f"{pid}: feature_id must resolve to a derived feature")
        bindings = parameter.get("engine_bindings", [])
        if consumption == "ENGINE_INPUT":
            if not isinstance(bindings, list) or not bindings:
                raise AnalystPackageError(f"{pid}: ENGINE_INPUT requires explicit engine_bindings")
            for binding in bindings:
                if not isinstance(binding, Mapping) or binding.get("engine") not in {
                    "native_score_core", "scoring_conceding_pathways",
                    "event_player_coach_bench_runtime", "stateful_tactical_mc"
                } or binding.get("run_label") != expected_run:
                    raise AnalystPackageError(f"{pid}: invalid engine binding identity")
                path = binding.get("payload_path")
                if not isinstance(path, list) or not path or any(not isinstance(x, str) or not x for x in path):
                    raise AnalystPackageError(f"{pid}: engine binding payload_path must be a non-empty string list")
                if binding.get("transformation") is None or binding.get("bound_value") is None:
                    raise AnalystPackageError(f"{pid}: engine binding requires transformation and bound_value")
                bound = binding["bound_value"]
                if isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(float(bound)):
                    raise AnalystPackageError(f"{pid}: engine bound_value must be finite numeric")
        elif bindings:
            raise AnalystPackageError(f"{pid}: non-engine-consumed parameters cannot carry engine_bindings")
    sample_counts = {key: len(rows) for key, rows in normalized_samples.items()}
    sample_target_met = all(count >= 5 for count in sample_counts.values())
    return {
        "status": "ANALYST_PACKAGE_VALIDATED" if sample_target_met else "ANALYST_PACKAGE_VALIDATED_PARTIAL_SAMPLE",
        "sample_quality": {
            "target_per_window": 5,
            "actual_counts": sample_counts,
            "status": "TARGET_MET" if sample_target_met else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            "policy": "One to four verified records may be used only as explicitly partial estimates; zero records remain UNKNOWN and are rejected.",
        },
        "package_id": package["package_id"],
        "acquisition_id": package["acquisition_id"],
        "analysis_id": package["analysis_id"],
        "run_label": expected_run,
        "source_ledger": [dict(x) for x in ledger],
        "raw_payload_sha256": sorted(hashes),
        "evidence_record_ids": sorted(evidence_set),
        "samples": normalized_samples,
        "analysis": dict(analysis),
        "parameters": [dict(x) for x in parameters],
        "unknown_parameter_ids": sorted(p["parameter_id"] for p in parameters if p["status"] == "UNKNOWN"),
        "forecast_usable_parameter_ids": sorted(p["parameter_id"] for p in parameters if p["status"] in USABLE and p.get("consumption") == "ENGINE_INPUT"),
        "descriptive_only_parameter_ids": sorted(p["parameter_id"] for p in parameters if p.get("consumption") == "DESCRIPTIVE_ONLY"),
        "execution_claim": "NOT_EXECUTED_BY_PACKAGE_VALIDATION",
    }


def validate_package_engine_bindings(package: Mapping[str, Any],
                                    engine_payloads: Mapping[str, Any]) -> dict[str, Any]:
    """Prove each forecast-usable parameter is present in a concrete engine input.

    engine_payloads shape: {engine_name: {"run1": ..., "run2l": ...}}.
    JSON paths are arrays of object keys/list indexes encoded as strings.
    """
    required_engines = {
        "native_score_core", "scoring_conceding_pathways",
        "event_player_coach_bench_runtime", "stateful_tactical_mc",
    }
    if not isinstance(engine_payloads, Mapping) or set(engine_payloads) != required_engines:
        raise AnalystPackageError("engine_payloads must contain exactly the four engine namespaces")
    checked = []
    for parameter in package.get("parameters", []):
        if parameter.get("consumption") != "ENGINE_INPUT" or parameter.get("status") == "UNKNOWN":
            continue
        for binding in parameter.get("engine_bindings", []):
            engine = binding["engine"]
            run_key = "run1" if binding["run_label"] == "RUN1" else "run2l"
            node = engine_payloads[engine][run_key]
            for part in binding["payload_path"]:
                if isinstance(node, Mapping) and part in node:
                    node = node[part]
                elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                    node = node[int(part)]
                else:
                    raise AnalystPackageError(
                        f"{parameter['parameter_id']}: engine binding path does not resolve in {engine}/{run_key}"
                    )
            expected = binding["bound_value"]
            if isinstance(node, bool) or not isinstance(node, (int, float)) or not math.isfinite(float(node)):
                raise AnalystPackageError(f"{parameter['parameter_id']}: bound engine input must be finite numeric")
            if not math.isclose(float(node), float(expected), rel_tol=0.0, abs_tol=1e-12):
                raise AnalystPackageError(f"{parameter['parameter_id']}: engine input value differs from declared bound_value")
            if not str(binding["transformation"]).strip():
                raise AnalystPackageError(f"{parameter['parameter_id']}: transformation description is empty")
            checked.append({
                "parameter_id": parameter["parameter_id"], "engine": engine,
                "run_label": binding["run_label"], "payload_path": list(binding["payload_path"]),
                "bound_value": float(node),
            })
    return {"status": "ENGINE_PARAMETER_BINDINGS_VERIFIED",
            "binding_count": len(checked), "bindings": checked}


def validate_independent_pair(run1: Mapping[str, Any], run2l: Mapping[str, Any],
                              fixture: Mapping[str, Any]) -> dict[str, Any]:
    """Validate both packages and reject cross-run IDs that falsely imply independence."""
    r1 = validate_analyst_package(run1, "RUN1", fixture)
    r2 = validate_analyst_package(run2l, "RUN2L", fixture)
    if r1["acquisition_id"] == r2["acquisition_id"]:
        raise AnalystPackageError("Run2-L must use a fresh acquisition chain")
    if r1["analysis_id"] == r2["analysis_id"]:
        raise AnalystPackageError("Run2-L must use a fresh analysis chain")
    if set(r1["evidence_record_ids"]) & set(r2["evidence_record_ids"]):
        raise AnalystPackageError("Run1 and Run2-L evidence record IDs must be independently reconstructed")
    partial = (r1["status"] == "ANALYST_PACKAGE_VALIDATED_PARTIAL_SAMPLE"
               or r2["status"] == "ANALYST_PACKAGE_VALIDATED_PARTIAL_SAMPLE")
    return {"status": "BOTH_ANALYST_PACKAGES_VALIDATED_PARTIAL_SAMPLE" if partial
            else "BOTH_ANALYST_PACKAGES_VALIDATED", "run1": r1, "run2l": r2,
            "sample_quality": {"run1": r1["sample_quality"], "run2l": r2["sample_quality"]},
            "server_consumption": "NOT_YET_PROVEN"}
