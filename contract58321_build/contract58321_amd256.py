"""AMD256 dual-sample workflow guards and same-response release assembly.

This module is deliberately an orchestration boundary, not a data provider or
an evidence authenticator. Acquisition and feature-building adapters must pass
traceable records into it; it never invents values.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence
import hashlib, json

CLASSES = ("1", "X", "2")

class AMD256GateError(ValueError):
    pass


def _dt(v: str) -> datetime:
    if not isinstance(v, str):
        raise AMD256GateError("match date must be timezone-aware ISO-8601")
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as e:
        raise AMD256GateError("invalid match date") from e
    if d.tzinfo is None or d.utcoffset() is None:
        raise AMD256GateError("match date must include timezone")
    return d.astimezone(timezone.utc)


def _fingerprint(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def validate_sample(sample: Mapping[str, Any], *, kind: str, kickoff_utc: str,
                    minimum: int = 5) -> dict:
    """Validate chronological, distinct, pre-kickoff sample of the required kind.

    kind='run1' accepts either venue for both teams. kind='run2l' enforces
    home-team home matches and away-team away matches separately.
    """
    if kind not in {"run1", "run2l"}:
        raise AMD256GateError("kind must be run1 or run2l")
    kickoff = _dt(kickoff_utc)
    required = ("home_team", "away_team")
    if any(not sample.get(k) for k in required):
        raise AMD256GateError("sample team identities are required")
    sides = ("home_team", "away_team")
    normalized = {}
    for side in sides:
        rows = sample.get(side)
        if not isinstance(rows, list) or len(rows) < minimum:
            raise AMD256GateError(f"{kind}:{side}: fewer than {minimum} matches")
        ids = [r.get("match_id") for r in rows]
        if any(not x for x in ids) or len(set(ids)) != len(ids):
            raise AMD256GateError(f"{kind}:{side}: missing or duplicate match IDs")
        parsed = []
        input_dates = []
        for r in rows:
            if not all(r.get(k) not in (None, "") for k in ("date", "venue", "opponent", "result", "source_id")):
                raise AMD256GateError(f"{kind}:{side}: incomplete match record")
            dt = _dt(r["date"])
            if dt >= kickoff:
                raise AMD256GateError(f"{kind}:{side}: post-kickoff match is ineligible")
            input_dates.append(dt)
            venue = str(r["venue"]).lower()
            if kind == "run2l":
                expected = "home" if side == "home_team" else "away"
                if venue != expected:
                    raise AMD256GateError(f"run2l:{side}: expected {expected}-venue match")
            parsed.append((dt, r))
        if input_dates != sorted(input_dates, reverse=True) or len(set(input_dates)) != len(input_dates):
            raise AMD256GateError(f"{kind}:{side}: records must be newest-first with distinct match dates")
        normalized[side] = [r for _, r in parsed]
    return {"kind": kind, "home_team": sample["home_team"], "away_team": sample["away_team"],
            "matches": normalized, "counts": {k: len(v) for k, v in normalized.items()},
            "match_ids": {k: [r["match_id"] for r in v] for k, v in normalized.items()},
            "fingerprint": _fingerprint(sample)}


def _prob_vector(vector: Mapping[str, float], label: str) -> dict[str, float]:
    if not isinstance(vector, Mapping) or set(vector) != set(CLASSES):
        raise AMD256GateError(f"{label}: exact 1/X/2 vector required")
    vals = {k: float(vector[k]) for k in CLASSES}
    if any(not (0 <= x <= 1) for x in vals.values()) or abs(sum(vals.values()) - 1) > 1e-8:
        raise AMD256GateError(f"{label}: invalid probability vector")
    return vals


def select_run1_class(vector: Mapping[str, float], draw_tie_band: float = 0.03) -> str:
    """Select one unconditional class, preserving the contract's <=3pp draw preference."""
    p = _prob_vector(vector, "Run1 selection")
    if not (0 <= draw_tie_band <= 1):
        raise AMD256GateError("draw_tie_band must be between zero and one")
    if max(p.values()) - min(p.values()) <= draw_tie_band:
        return "X"
    return max(CLASSES, key=lambda c: p[c])


def hard_zero(vector: Mapping[str, float], frozen_run1: str) -> dict:
    if frozen_run1 not in CLASSES:
        raise AMD256GateError("frozen Run1 class must be 1/X/2")
    pre = _prob_vector(vector, "Run2-L pre-Hard-Zero")
    remaining = [c for c in CLASSES if c != frozen_run1]
    denom = sum(pre[c] for c in remaining)
    if denom <= 0:
        raise AMD256GateError("Run2-L has no probability mass outside frozen Run1 class")
    conditional = {c: (0.0 if c == frozen_run1 else pre[c] / denom) for c in CLASSES}
    selected = max(remaining, key=lambda c: conditional[c])
    return {"pre_hard_zero": pre, "removed_class": frozen_run1,
            "conditional": conditional, "selected": selected,
            "excluded_class": next(c for c in CLASSES if c not in {frozen_run1, selected})}


def assemble_same_response(run1_vector: Mapping[str, float], run2l_pre_vector: Mapping[str, float],
                           *, run1_sample: Mapping[str, Any], run2l_sample: Mapping[str, Any],
                           run1_engine_status: str, run2l_engine_status: str) -> dict:
    """Return Run1, independently rebuilt Run2-L and union only after both pass."""
    if run1_engine_status != "EXECUTED_QC_PASSED" or run2l_engine_status != "EXECUTED_QC_PASSED":
        raise AMD256GateError("both Run1 and Run2-L must have executed and passed QC")
    r1 = _prob_vector(run1_vector, "Run1")
    r1_selected = select_run1_class(r1)
    r2 = hard_zero(run2l_pre_vector, r1_selected)
    if r2["selected"] == r1_selected:
        raise AMD256GateError("Hard-Zero contract violation: Run2-L selected frozen Run1 class")
    union = "".join(c for c in CLASSES if c in {r1_selected, r2["selected"]})
    return {
        "status": "AMD256_SAME_RESPONSE_RELEASE_QC_PASSED",
        "run1": {"status": "EXECUTED_QC_PASSED", "probabilities": r1,
                 "selected": r1_selected, "sample_fingerprint": run1_sample["fingerprint"]},
        "run2l": {"status": "EXECUTED_QC_PASSED", **r2,
                  "sample_fingerprint": run2l_sample["fingerprint"]},
        "combined_union": {"selection": union, "excluded_class": r2["excluded_class"],
                           "interpretation": "set union of two selections; not a calibrated probability"},
        "sample_independence": {"run1_match_ids": run1_sample["match_ids"],
                                "run2l_match_ids": run2l_sample["match_ids"],
                                "same_sample_fingerprint": run1_sample["fingerprint"] == run2l_sample["fingerprint"]},
    }


def execute_dual_sample_flow(*, run1_sample: Mapping[str, Any], run2l_sample: Mapping[str, Any],
                             kickoff_utc: str,
                             run1_executor: Callable[[dict], Mapping[str, Any]],
                             run2l_executor: Callable[[dict, str], Mapping[str, Any]]) -> dict:
    """Enforce sequencing: Run1 first/frozen, then independently built Run2-L.

    Executors must return {'status':'EXECUTED_QC_PASSED','probabilities':{...}}.
    The function does not acquire data or claim source authenticity.
    """
    r1_data = validate_sample(run1_sample, kind="run1", kickoff_utc=kickoff_utc)
    r1_out = run1_executor(r1_data)
    if r1_out.get("status") != "EXECUTED_QC_PASSED":
        return {"status": "PARTIAL", "run1": r1_out, "run2l": {"status": "NOT_EXECUTED"},
                "combined_union": {"status": "NOT_RELEASED"}}
    r1_vec = _prob_vector(r1_out.get("probabilities"), "Run1 executor")
    frozen = select_run1_class(r1_vec)
    r2_data = validate_sample(run2l_sample, kind="run2l", kickoff_utc=kickoff_utc)
    if r1_data["fingerprint"] == r2_data["fingerprint"]:
        raise AMD256GateError("Run1 and Run2-L must be separately constructed manifests")
    r2_out = run2l_executor(r2_data, frozen)
    if r2_out.get("status") != "EXECUTED_QC_PASSED":
        return {"status": "PARTIAL", "run1": r1_out, "run2l": r2_out,
                "combined_union": {"status": "NOT_RELEASED"}}
    return assemble_same_response(r1_vec, r2_out.get("probabilities"), run1_sample=r1_data,
                                  run2l_sample=r2_data, run1_engine_status=r1_out["status"],
                                  run2l_engine_status=r2_out["status"])