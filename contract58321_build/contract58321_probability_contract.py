"""AMD272 canonical joint-score to 1X2 probability reconciliation.

This module deliberately does not fuse uncalibrated model outputs. It provides
one auditable aggregation path from a supplied joint score grid to 1/X/2.
A finite grid is an approximation to full support; the omitted tail is exposed
as an absolute error bound rather than silently treated as known class mass.
"""
from __future__ import annotations

from math import isfinite
from typing import Mapping

CLASSES = ("1", "X", "2")


def aggregate_joint_score_grid(
    grid: Mapping[str, float],
    *,
    tail_mass: float,
    max_tail_mass: float = 1e-10,
    normalization_tolerance: float = 1e-10,
) -> dict:
    """Derive 1/X/2 from score cells, preserving a declared finite-grid bound.

    Cell keys must be '<home_goals>-<away_goals>'. The returned class vector is
    conditional on the represented grid mass (grid mass is normalized to one).
    Since omitted mass is unknown by class, each released class probability has
    an absolute error bounded by tail_mass. Callers must retain this bound.
    """
    if not isinstance(grid, Mapping) or not grid:
        raise ValueError("non-empty joint score grid required")
    if not (isfinite(tail_mass) and 0 <= tail_mass < 1):
        raise ValueError("tail_mass must be finite and in [0,1)")
    if not (isfinite(max_tail_mass) and 0 <= max_tail_mass < 1):
        raise ValueError("max_tail_mass must be finite and in [0,1)")
    if tail_mass > max_tail_mass:
        raise ValueError("score-grid tail exceeds the declared aggregation tolerance")

    masses = {c: 0.0 for c in CLASSES}
    grid_mass = 0.0
    for score, raw_probability in grid.items():
        if not isinstance(score, str) or score.count("-") != 1:
            raise ValueError(f"invalid score key: {score!r}")
        left, right = score.split("-")
        if not left.isdigit() or not right.isdigit():
            raise ValueError(f"invalid score key: {score!r}")
        probability = float(raw_probability)
        if not isfinite(probability) or probability < 0:
            raise ValueError(f"invalid probability for score {score}")
        home, away = int(left), int(right)
        outcome = "1" if home > away else "X" if home == away else "2"
        masses[outcome] += probability
        grid_mass += probability

    if grid_mass <= 0 or abs((grid_mass + tail_mass) - 1.0) > normalization_tolerance:
        raise ValueError("joint score grid plus declared tail must sum to one")

    vector = {c: masses[c] / grid_mass for c in CLASSES}
    if any(not isfinite(p) or p < 0 for p in vector.values()):
        raise ArithmeticError("aggregated class probability is invalid")
    if abs(sum(vector.values()) - 1.0) > normalization_tolerance:
        raise ArithmeticError("aggregated 1X2 vector does not sum to one")

    top_score = max(grid, key=lambda score: float(grid[score]))
    top_class = max(CLASSES, key=lambda c: (vector[c], c == "X"))
    return {
        "vector": vector,
        "grid_mass": grid_mass,
        "tail_mass": tail_mass,
        "absolute_class_probability_error_bound": tail_mass,
        "top_exact_score": top_score,
        "top_aggregated_class": top_class,
        "basis": "single_joint_score_grid",
        "status": "AGGREGATED_WITH_EXPLICIT_TAIL_BOUND",
    }
