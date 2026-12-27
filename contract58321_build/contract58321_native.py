"""Contract 58321 native numerical core (transparent SciPy-backed implementation).

This is an executable score-distribution / Run1 / independent Run2-L core.
It does NOT claim to implement unavailable live-data acquisition, a fitted tactical model,
production deployment, or calibrated coefficients. Tactical/coach/player effects must be
supplied as evidence-backed log-rate effects by the caller; unknown effects are not imputed.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from math import exp, factorial, isfinite, sqrt
from scipy.stats import poisson, skellam
from typing import Dict, Iterable, Mapping, Optional, Tuple
import hashlib, json, random

CLASSES = ("1", "X", "2")

@dataclass(frozen=True)
class RunConfig:
    home_lambda: float
    away_lambda: float
    max_goals: int = 15  # initial grid floor; support expands adaptively
    tail_tolerance: float = 1e-12  # numerical residual target, never a decision stop gate
    seed: int = 58321
    samples: int = 200_000
    kickoff_utc: Optional[str] = None

@dataclass
class Distribution:
    grid: Dict[str, float]
    tail_mass: float
    p1: float
    px: float
    p2: float
    lambda_home: float
    lambda_away: float

    def vector(self):
        return {"1": self.p1, "X": self.px, "2": self.p2}


def _poisson_pmf(lam: float, k: int) -> float:
    if lam < 0 or not isfinite(lam):
        raise ValueError("lambda must be finite and >= 0")
    return exp(-lam) * lam**k / factorial(k) if lam else (1.0 if k == 0 else 0.0)


def apply_log_effects(base_lambda: float, effects: Mapping[str, float]) -> float:
    """Apply caller-supplied, evidence-backed log-rate effects. No default weights."""
    if base_lambda <= 0 or not isfinite(base_lambda):
        raise ValueError("base lambda must be finite and > 0")
    total = 0.0
    for name, value in effects.items():
        if not isinstance(value, (int, float)) or not isfinite(value):
            raise ValueError(f"invalid effect for {name}")
        total += float(value)
    out = base_lambda * exp(total)
    if not isfinite(out) or out <= 0:
        raise ValueError("invalid adjusted lambda")
    return out


def score_distribution(home_lambda: float, away_lambda: float, max_goals: int = 15,
                       tail_tolerance: float = 1e-12) -> Distribution:
    """Adaptive exact-score grid plus independently evaluated 1X2 probabilities.

    ``max_goals`` is an initial support floor, not a hard truncation limit. The
    score grid expands automatically until the omitted joint Poisson mass is at
    or below ``tail_tolerance``. 1X2 classes are computed from the Skellam
    distribution of (home goals - away goals), so omitted score-grid cells are
    never silently discarded or renormalized into a biased 1X2 vector.
    """
    if not (isfinite(home_lambda) and isfinite(away_lambda)) or home_lambda <= 0 or away_lambda <= 0:
        raise ValueError("lambdas must be finite and positive")
    if max_goals < 1:
        raise ValueError("initial max_goals must be >= 1")
    if not (isfinite(tail_tolerance) and 0 < tail_tolerance < 1e-6):
        raise ValueError("tail_tolerance must be finite and in (0, 1e-6)")

    # Find sufficient support directly from marginal quantiles, then verify the
    # joint residual. This replaces the old fixed 15-goal cutoff and fail-closed gate.
    per_side = tail_tolerance / 2.0
    kh = int(poisson.ppf(1.0 - per_side, home_lambda))
    ka = int(poisson.ppf(1.0 - per_side, away_lambda))
    if kh < 0: kh = 0
    if ka < 0: ka = 0
    support = max(max_goals, kh, ka)
    while True:
        joint_mass = float(poisson.cdf(support, home_lambda) * poisson.cdf(support, away_lambda))
        tail = max(0.0, 1.0 - joint_mass)
        if tail <= tail_tolerance:
            break
        # Numerical quantile correction; expand rather than stop.
        support = max(support + 1, int(support * 1.25) + 1)

    hp = poisson.pmf(range(support + 1), home_lambda)
    ap = poisson.pmf(range(support + 1), away_lambda)
    grid: Dict[str, float] = {}
    for h, ph in enumerate(hp):
        for a, pa in enumerate(ap):
            grid[f"{h}-{a}"] = float(ph * pa)

    # D = H - A follows Skellam(mu_home, mu_away). These class masses include
    # the complete infinite score space, including cells outside the displayed grid.
    p1 = float(skellam.sf(0, home_lambda, away_lambda))
    px = float(skellam.pmf(0, home_lambda, away_lambda))
    p2 = float(skellam.cdf(-1, home_lambda, away_lambda))
    total = p1 + px + p2
    if not all(isfinite(x) and x >= 0 for x in (p1, px, p2)) or not isfinite(total) or total <= 0:
        raise ArithmeticError("1X2 probability evaluation failed; numerical refinement required")
    # Correct only floating-point roundoff, not omitted probability mass.
    p1, px, p2 = p1 / total, px / total, p2 / total
    return Distribution(grid, tail, p1, px, p2, home_lambda, away_lambda)


def select_run1(dist: Distribution, tie_tolerance: float = 1e-12, tail_tolerance: float = 1e-8) -> str:
    # 1X2 is based on the complete Skellam class probabilities, not the finite
    # displayed score grid. A residual grid tail is disclosed and auto-refined
    # by score_distribution; it is not a reason to suppress a valid class pick.
    v = dist.vector()
    if any((not isfinite(x) or x < 0) for x in v.values()) or abs(sum(v.values()) - 1.0) > 1e-10:
        raise ArithmeticError("invalid full-space 1X2 probability vector")
    m = max(v.values())
    tied = [k for k, x in v.items() if abs(x-m) <= tie_tolerance]
    # Contract tie rule: X preference only when max-min <= 3 percentage points.
    if max(v.values()) - min(v.values()) <= 0.03 + tie_tolerance:
        return "X"
    if len(tied) == 1: return tied[0]
    return "X" if "X" in tied else tied[0]


def run2_hard_zero(independent: Distribution, removed_class: str) -> dict:
    if removed_class not in CLASSES: raise ValueError("removed class must be 1/X/2")
    raw = independent.vector()
    retained = [c for c in CLASSES if c != removed_class]
    denom = sum(raw[c] for c in retained)
    if denom <= 0: raise ValueError("zero retained mass; cannot normalize")
    cond = {c: (raw[c] / denom if c in retained else 0.0) for c in CLASSES}
    # Resolve exact survivor ties consistently in favour of draw when X remains.
    chosen = max(retained, key=lambda c: (cond[c], c == "X"))
    return {"pre_hard_zero": raw, "removed_class": removed_class,
            "denominator": denom, "conditional": cond, "selected": chosen}


def monte_carlo(config: RunConfig) -> dict:
    """Reproducible independent-Poisson sampling diagnostic; not tactical MC."""
    if config.samples < 1: raise ValueError("samples must be positive")
    rng = random.Random(config.seed)
    counts = {c: 0 for c in CLASSES}
    # Knuth Poisson sampler; transparent and deterministic for this implementation.
    def draw(lam):
        limit = exp(-lam); k = 0; prod = 1.0
        while prod > limit:
            k += 1; prod *= rng.random()
        return k - 1
    for _ in range(config.samples):
        h, a = draw(config.home_lambda), draw(config.away_lambda)
        counts["1" if h > a else "X" if h == a else "2"] += 1
    probs = {c: counts[c] / config.samples for c in CLASSES}
    mcse = {c: sqrt(probs[c] * (1-probs[c]) / config.samples) for c in CLASSES}
    return {"seed": config.seed, "rng": "python.random.MT19937", "attempted": config.samples,
            "accepted": config.samples, "rejected": 0, "counts": counts,
            "probabilities": probs, "mcse": mcse,
            "status": "EXECUTED_BASELINE_ONLY"}


def validate_distribution(dist: Distribution, tolerance: float = 1e-8) -> dict:
    grid_mass = sum(dist.grid.values())
    class_mass = dist.p1 + dist.px + dist.p2
    checks = {
        "grid_plus_tail_equals_one": abs(grid_mass + dist.tail_mass - 1.0) <= tolerance,
        "full_space_class_probabilities_sum_to_one": abs(class_mass - 1.0) <= tolerance,
        "adaptive_grid_tail_within_tolerance": dist.tail_mass <= tolerance,
        "nonnegative_cells": all(x >= -tolerance for x in dist.grid.values()),
        "tail_nonnegative": dist.tail_mass >= -tolerance,
    }
    return {"checks": checks, "pass": all(checks.values()),
            "grid_mass": grid_mass, "tail_mass": dist.tail_mass, "class_mass": class_mass,
            "class_probability_basis": "full-space Skellam distribution; independent of displayed finite score grid"}


def independent_run_manifest(run_id: str, config: RunConfig, dist: Distribution) -> dict:
    payload = {"run_id": run_id, "config": asdict(config), "distribution": dist.grid,
               "vector": dist.vector(), "tail": dist.tail_mass}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return {"run_id": run_id, "namespace": run_id, "config": asdict(config),
            "derived_fingerprint": fingerprint, "distribution": dist.grid,
            "vector": dist.vector(), "tail_mass": dist.tail_mass}


def execute_pair(run1_config: RunConfig, run2_config: RunConfig) -> dict:
    """Two independent constructions. Shared raw facts are not passed as derived state."""
    r1 = score_distribution(run1_config.home_lambda, run1_config.away_lambda, run1_config.max_goals, run1_config.tail_tolerance)
    r2 = score_distribution(run2_config.home_lambda, run2_config.away_lambda, run2_config.max_goals, run2_config.tail_tolerance)
    pick1 = select_run1(r1, tail_tolerance=run1_config.tail_tolerance)
    # Preserve Run2-L's independent raw 1/X/2 pick BEFORE the contract Hard-Zero.
    # The conditional survivor is a separate diagnostic and must never be mislabeled
    # as the independent Run2-L prediction.
    pick2_raw = select_run1(r2, tail_tolerance=run2_config.tail_tolerance)
    r2l = run2_hard_zero(r2, pick1)
    return {
        "run1": {"distribution": asdict(r1), "selected": pick1,
                 "manifest": independent_run_manifest("RUN1", run1_config, r1),
                 "qc": validate_distribution(r1)},
        "run2l": {"distribution": asdict(r2), "independent_selected": pick2_raw, "hard_zero": r2l,
                  "manifest": independent_run_manifest("RUN2L", run2_config, r2),
                  "qc": validate_distribution(r2)},
        "warning": "Independent inputs/configs are caller responsibility; identical configs are not evidence of independence. This core is a Poisson baseline, not the full tactical/stateful engine."
    }

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=float, required=True)
    p.add_argument("--away", type=float, required=True)
    p.add_argument("--samples", type=int, default=200000)
    p.add_argument("--seed", type=int, default=58321)
    a = p.parse_args()
    cfg = RunConfig(a.home, a.away, samples=a.samples, seed=a.seed)
    d = score_distribution(a.home, a.away, cfg.max_goals)
    print(json.dumps({"distribution": asdict(d), "run1_pick": select_run1(d),
                      "monte_carlo": monte_carlo(cfg), "qc": validate_distribution(d)}, indent=2))