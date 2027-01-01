"""Contract 58321: fail-closed calibrated two-of-three decision gate.

This module evaluates a two-outcome (Double Chance) candidate. It does not
force a pick. A candidate is released only if (a) the least-likely outcome is
below 15% in the calibrated fused vector and (b) the exact top-two rule has a
strictly greater-than-85% Wilson 95% lower confidence bound on a chronological,
no-leakage holdout of at least 100 matches.
"""
from __future__ import annotations
import math
from typing import Mapping

CLASSES = ("1", "X", "2")


class DoubleChanceGateError(ValueError):
    pass


def wilson_lower_bound(successes: int, trials: int, z: float = 1.96) -> float:
    if isinstance(successes, bool) or isinstance(trials, bool):
        raise DoubleChanceGateError("boolean counts are invalid")
    if not isinstance(successes, int) or not isinstance(trials, int):
        raise DoubleChanceGateError("counts must be integers")
    if trials < 1 or successes < 0 or successes > trials:
        raise DoubleChanceGateError("invalid binomial counts")
    if not math.isfinite(z) or z <= 0:
        raise DoubleChanceGateError("z must be finite and positive")
    p = successes / trials
    z2 = z * z
    d = 1.0 + z2 / trials
    center = p + z2 / (2.0 * trials)
    radius = z * math.sqrt(p * (1.0-p) / trials + z2 / (4.0*trials*trials))
    return (center-radius)/d


def evaluate_double_chance(probabilities: Mapping[str, float],
                            validation: Mapping[str, object],
                            threshold: float = 0.85) -> dict:
    if not isinstance(probabilities, Mapping) or set(probabilities) != set(CLASSES):
        raise DoubleChanceGateError("probabilities must contain exactly 1, X, 2")
    p = {}
    for c in CLASSES:
        v = probabilities[c]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise DoubleChanceGateError(f"invalid probability: {c}")
        p[c] = float(v)
    if abs(sum(p.values())-1.0) > 1e-8:
        raise DoubleChanceGateError("probabilities must sum to one")
    if not isinstance(validation, Mapping):
        raise DoubleChanceGateError("chronological holdout validation is required")
    if validation.get("method") != "CHRONOLOGICAL_ROLLING_ORIGIN_TOP_TWO":
        raise DoubleChanceGateError("wrong holdout method")
    if validation.get("no_leakage") is not True:
        raise DoubleChanceGateError("no-leakage proof is required")
    n, hits = validation.get("holdout_matches"), validation.get("covered_matches")
    if isinstance(n, bool) or not isinstance(n, int) or n < 100:
        raise DoubleChanceGateError("at least 100 chronological holdout matches required")
    if isinstance(hits, bool) or not isinstance(hits, int) or not 0 <= hits <= n:
        raise DoubleChanceGateError("invalid covered_matches")
    if not math.isfinite(threshold) or not 0.85 <= threshold < 1:
        raise DoubleChanceGateError("threshold must be in [0.85, 1)")
    excluded = min(CLASSES, key=lambda c: p[c])
    selected = [c for c in CLASSES if c != excluded]
    predicted_coverage = 1.0-p[excluded]
    # Conditional probabilities after excluding the least-likely class.
    # Do not assume a 50/50 split: preserve the relative mass of survivors.
    survivor_mass = sum(p[c] for c in selected)
    if survivor_mass <= 0 or not math.isfinite(survivor_mass):
        raise DoubleChanceGateError("remaining outcome probability mass is invalid")
    conditional_probabilities = {
        c: p[c] / survivor_mass for c in selected
    }
    empirical = hits/n
    lower = wilson_lower_bound(hits, n)
    reasons = []
    if p[excluded] >= 0.15:
        reasons.append("EXCLUDED_OUTCOME_PROBABILITY_NOT_BELOW_15_PERCENT")
    if lower <= threshold:
        reasons.append("HOLDOUT_95CI_LOWER_BOUND_NOT_ABOVE_85_PERCENT")
    return {
        "status": "BLOCKED" if reasons else "VALIDATED_TOP_TWO_CANDIDATE",
        "selected_outcomes": [] if reasons else selected,
        "excluded_outcome": excluded,
        "excluded_probability": p[excluded],
        "predicted_coverage": predicted_coverage,
        "conditional_probabilities_after_exclusion": conditional_probabilities,
        "holdout_matches": n,
        "holdout_covered_matches": hits,
        "holdout_empirical_coverage": empirical,
        "holdout_wilson_95_lower_bound": lower,
        "threshold": threshold,
        "validation_id": validation.get("validation_id"),
        "reasons": reasons,
    }
