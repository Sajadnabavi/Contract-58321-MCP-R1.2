"""AMD272 executable non-blocking evidence recovery coordinator.

This coordinator isolates Run1, Run2-L, and individual consumer modules.
It never invents evidence or turns UNKNOWN into a numeric value.  It is an
orchestration primitive: production integration must supply real acquisition
and consumer adapters and retain their returned provenance.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from typing import Any, Callable, Mapping

RUNS = ("RUN1", "RUN2L")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class RecoveryContractError(ValueError):
    """Raised for malformed coordinator contracts, not ordinary provider outages."""


@dataclass(frozen=True)
class Stage:
    name: str
    consumer: Callable[[Mapping[str, Any]], Mapping[str, Any]]


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                     allow_nan=False, default=str).encode("utf-8")
    return sha256(raw).hexdigest()


def _error(exc: Exception) -> dict:
    return {"status": "UNAVAILABLE", "error_type": type(exc).__name__,
            "reason": str(exc)[:500]}


def _validate_acquisition(run_id: str, package: Any) -> dict:
    if not isinstance(package, Mapping):
        raise RecoveryContractError(f"{run_id}: acquisition must return a mapping")
    acquisition_id = str(package.get("acquisition_id", "")).strip()
    if not acquisition_id:
        raise RecoveryContractError(f"{run_id}: acquisition_id is required")
    evidence_ids = package.get("evidence_record_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids:
        raise RecoveryContractError(f"{run_id}: evidence_record_ids must be a non-empty list")
    if any(not str(x).strip() for x in evidence_ids) or len(set(evidence_ids)) != len(evidence_ids):
        raise RecoveryContractError(f"{run_id}: evidence record IDs must be unique and non-empty")
    sources = package.get("source_ledger")
    if not isinstance(sources, list) or not sources:
        raise RecoveryContractError(f"{run_id}: source_ledger must be a non-empty list")
    source_ids = [str(x.get("source_id", "")).strip() for x in sources if isinstance(x, Mapping)]
    if len(source_ids) != len(sources) or any(not x for x in source_ids) or len(set(source_ids)) != len(source_ids):
        raise RecoveryContractError(f"{run_id}: source IDs must be unique and non-empty")
    source_fingerprints = []
    for source in sources:
        source_key = str(source.get("url") or source.get("source_url") or source.get("source_key") or "").strip()
        payload_hash = str(source.get("payload_sha256", "")).strip().lower()
        if not source_key:
            raise RecoveryContractError(f"{run_id}: each source requires a stable source_key/source_url")
        if not _SHA256_RE.fullmatch(payload_hash):
            raise RecoveryContractError(f"{run_id}: each source requires a valid 64-character lowercase SHA-256 payload hash")
        if source_key.lower().startswith(("http://", "https://")):
            parsed = urlsplit(source_key)
            if not parsed.netloc:
                raise RecoveryContractError(f"{run_id}: source URL must have a valid host")
            normalized_query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)))
            source_key = urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"),
                                     normalized_query, ""))
        else:
            source_key = source_key.rstrip("/")
        source_fingerprints.append((source_key, payload_hash))
    samples = package.get("samples")
    if not isinstance(samples, Mapping):
        raise RecoveryContractError(f"{run_id}: samples mapping is required")
    return {"acquisition_id": acquisition_id, "evidence_record_ids": list(evidence_ids),
            "source_ids": source_ids, "source_fingerprints": source_fingerprints, "samples": dict(samples),
            "payload_sha256": _digest(dict(package)), "package": dict(package)}


def _consumer_result(run_id: str, stage: Stage, evidence: Mapping[str, Any]) -> dict:
    try:
        result = stage.consumer(evidence)
        if not isinstance(result, Mapping):
            raise RecoveryContractError("consumer must return a mapping")
        required = ("input_ids", "method", "output", "consumer_id")
        missing = [key for key in required if result.get(key) in (None, "", [], {})]
        if missing:
            return {"status": "PARTIAL", "reason": "missing execution proof: " + ", ".join(missing),
                    "result": dict(result)}
        input_ids = set(str(x) for x in result["input_ids"])
        eligible_ids = set(str(x) for x in evidence["evidence_record_ids"])
        if not input_ids or not input_ids.issubset(eligible_ids):
            return {"status": "PARTIAL", "reason": "consumer input IDs are not bound to this run's evidence",
                    "result": dict(result)}
        return {"status": "EXECUTED", "method": str(result["method"]),
                "consumer_id": str(result["consumer_id"]), "input_ids": sorted(input_ids),
                "output": result["output"], "output_sha256": _digest(result["output"])}
    except Exception as exc:
        return _error(exc)


def execute_non_blocking_recovery(
    acquire_run1: Callable[[], Mapping[str, Any]],
    acquire_run2l: Callable[[], Mapping[str, Any]],
    stages: list[Stage],
) -> dict:
    """Acquire each run independently, then attempt every eligible consumer.

    Provider exceptions and consumer exceptions are isolated.  No package,
    evidence ID, or derived output is copied from one run to the other.
    """
    if not callable(acquire_run1) or not callable(acquire_run2l):
        raise RecoveryContractError("both independent acquisition callables are required")
    if not stages or any(not isinstance(x, Stage) or not x.name or not callable(x.consumer) for x in stages):
        raise RecoveryContractError("at least one valid named Stage is required")
    names = [x.name for x in stages]
    if len(set(names)) != len(names):
        raise RecoveryContractError("stage names must be unique")

    acquired = {}
    for run_id, acquire in (("RUN1", acquire_run1), ("RUN2L", acquire_run2l)):
        try:
            acquired[run_id] = {"status": "ACQUIRED", **_validate_acquisition(run_id, acquire())}
        except Exception as exc:
            acquired[run_id] = _error(exc)

    if all(acquired[r]["status"] == "ACQUIRED" for r in RUNS):
        a, b = acquired["RUN1"], acquired["RUN2L"]
        if a["acquisition_id"] == b["acquisition_id"]:
            acquired["RUN1"] = {"status": "INVALID", "reason": "Run1 and Run2-L acquisition IDs are reused"}
            acquired["RUN2L"] = {"status": "INVALID", "reason": "Run1 and Run2-L acquisition IDs are reused"}
        elif set(a["evidence_record_ids"]) & set(b["evidence_record_ids"]):
            acquired["RUN1"] = {"status": "INVALID", "reason": "Run1 and Run2-L evidence record IDs overlap"}
            acquired["RUN2L"] = {"status": "INVALID", "reason": "Run1 and Run2-L evidence record IDs overlap"}
        elif set(a["source_fingerprints"]) & set(b["source_fingerprints"]):
            acquired["RUN1"] = {"status": "INVALID", "reason": "Run1 and Run2-L reused identical source endpoint payload fingerprints"}
            acquired["RUN2L"] = {"status": "INVALID", "reason": "Run1 and Run2-L reused identical source endpoint payload fingerprints"}

    executions = {}
    for run_id in RUNS:
        executions[run_id] = {}
        evidence = acquired[run_id]
        for stage in stages:
            if evidence["status"] != "ACQUIRED":
                executions[run_id][stage.name] = {
                    "status": "NOT_EXECUTED", "reason": "run acquisition unavailable; other run remains independent"}
                continue
            executions[run_id][stage.name] = _consumer_result(run_id, stage, evidence)

    counts = {}
    for run_id in RUNS:
        values = list(executions[run_id].values())
        counts[run_id] = {"executed": sum(x["status"] == "EXECUTED" for x in values),
                          "partial": sum(x["status"] == "PARTIAL" for x in values),
                          "unavailable": sum(x["status"] == "UNAVAILABLE" for x in values),
                          "not_executed": sum(x["status"] == "NOT_EXECUTED" for x in values)}
    all_modules_executed = all(
        executions[run_id][stage.name]["status"] == "EXECUTED"
        for run_id in RUNS for stage in stages
    )
    return {"amendment": "AMD272", "status": "EXECUTED" if all_modules_executed else "PARTIAL",
            "run_acquisition": {r: {k: v for k, v in acquired[r].items() if k != "package"}
                               for r in RUNS},
            "module_execution": executions, "counts": counts,
            "policy": {"no_global_stop": True, "unknown_is_not_zero": True,
                       "runs_independent": True, "executed_requires_input_method_output_consumer": True}}
