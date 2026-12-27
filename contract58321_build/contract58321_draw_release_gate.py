"""AMD268 fail-closed Double Chance release guard for results-only baselines.

AMD257 may calculate a diagnostic union, but it has no calibrated AMD249 draw guard
and does not numerically consume the full independent AMD267 draw pathways. Therefore
the union must never be exposed as an authorized final Double Chance recommendation.
"""
from __future__ import annotations
from typing import Any, Mapping

BLOCKED = "BLOCKED_NOT_CALIBRATED"

def apply_draw_release_gate(result: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve raw candidate diagnostics while blocking unauthorized final coverage."""
    if not isinstance(result, Mapping):
        raise TypeError("result must be a mapping")
    out = dict(result)
    classes = dict(out.get("forecast_classes") or {})
    if classes.get("double_chance_union") != BLOCKED:
        candidate = classes.pop("double_chance_union", None)
        if candidate is not None:
            classes["candidate_union_diagnostic"] = candidate
    classes["double_chance_union"] = BLOCKED
    classes["double_chance_release"] = {
        "status": BLOCKED,
        "authorized": False,
        "reason_codes": [
            "AMD249_CALIBRATED_DRAW_GUARD_NOT_SUPPLIED",
            "AMD267_DRAW_PATHWAY_NUMERIC_CONSUMPTION_NOT_PROVEN",
            "AMD257_RESULTS_ONLY_POISSON_BASELINE",
        ],
        "policy": "Do not force X by quota. Do not release 12/1X/X2/12 coverage as a final contract output until both independent runs numerically consume provenance-backed draw-pathway parameters and AMD249 passes chronological draw-specific calibration.",
    }
    out["forecast_classes"] = classes
    release = dict(out.get("contract_release_gate") or {})
    reasons = list(release.get("blocking_reasons") or [])
    for reason in classes["double_chance_release"]["reason_codes"]:
        if reason not in reasons:
            reasons.append(reason)
    release["status"] = "BLOCKED_DRAW_RELEASE_GUARD"
    release["double_chance_authorization"] = "BLOCKED"
    release["blocking_reasons"] = reasons
    out["contract_release_gate"] = release
    out["draw_release_guard"] = classes["double_chance_release"]
    return out
