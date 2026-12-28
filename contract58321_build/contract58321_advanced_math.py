"""AMD291 posterior-predictive uncertainty diagnostic; not a released forecast."""
from __future__ import annotations
from math import exp, isfinite, sqrt
import random
from typing import Sequence

CLASSES = ("1", "X", "2")


def _poisson_draw(rng: random.Random, rate: float) -> int:
    if rate < 30:
        limit = exp(-rate)
        product = 1.0
        count = 0
        while product > limit:
            count += 1
            product *= rng.random()
        return count - 1
    raise ValueError("Poisson rate >= 30 is outside the football scoring domain")


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lo = int(position)
    hi = min(lo + 1, len(ordered) - 1)
    fraction = position - lo
    return ordered[lo] * (1.0 - fraction) + ordered[hi] * fraction


def posterior_predictive_team_diagnostic(
    home_goals_for: Sequence[int], away_goals_for: Sequence[int], *,
    simulations: int = 50000, seed: int = 58321,
    prior_shape: float = 0.5, prior_rate: float = 0.5,
) -> dict:
    """Propagate Gamma-Poisson rate uncertainty into an independent score diagnostic.

    Each team's rate posterior is Gamma(prior_shape + total_goals,
    prior_rate + matches). Each replicate draws a fresh rate and then a Poisson
    score. The result is explicitly not eligible as a fixture forecast.
    """
    for label, rows in (("home", home_goals_for), ("away", away_goals_for)):
        if not isinstance(rows, (list, tuple)) or not rows:
            raise ValueError(f"{label} scoring sample must be a non-empty sequence")
        if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in rows):
            raise ValueError(f"{label} goals must be non-negative integers")
    if isinstance(simulations, bool) or not isinstance(simulations, int) or simulations < 1000:
        raise ValueError("at least 1000 simulations are required")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if not (isfinite(prior_shape) and prior_shape > 0 and isfinite(prior_rate) and prior_rate > 0):
        raise ValueError("Gamma prior parameters must be finite and positive")

    hs, hr = prior_shape + sum(home_goals_for), prior_rate + len(home_goals_for)
    ass, ar = prior_shape + sum(away_goals_for), prior_rate + len(away_goals_for)
    rng = random.Random(seed)
    counts = {c: 0 for c in CLASSES}
    h_rates, a_rates, h_scores, a_scores = [], [], [], []
    score_counts = {}
    for _ in range(simulations):
        lh = rng.gammavariate(hs, 1.0 / hr)
        la = rng.gammavariate(ass, 1.0 / ar)
        hg, ag = _poisson_draw(rng, lh), _poisson_draw(rng, la)
        cls = "1" if hg > ag else "X" if hg == ag else "2"
        counts[cls] += 1
        key = f"{hg}-{ag}"
        score_counts[key] = score_counts.get(key, 0) + 1
        h_rates.append(lh); a_rates.append(la)
        h_scores.append(float(hg)); a_scores.append(float(ag))

    probs = {c: counts[c] / simulations for c in CLASSES}
    mcse = {c: sqrt(probs[c] * (1.0 - probs[c]) / simulations) for c in CLASSES}
    return {
        "status": "EXECUTED_RESULTS_ONLY_POSTERIOR_PREDICTIVE_DIAGNOSTIC",
        "forecast_release_eligible": False,
        "scope": "INDEPENDENT_TEAM_SCORING_RATE_DIAGNOSTIC_NOT_FIXTURE_MODEL",
        "limitations": [
            "no opponent-quality, venue, or league-strength adjustment",
            "no xG, shot quality, lineup, player, coach, event, or tactical inputs",
            "independent scoring rates do not model defensive matchup or goal dependence",
            "Monte Carlo error does not measure model misspecification",
        ],
        "posterior": {
            "home_scoring_rate": {"family": "Gamma", "shape": hs, "rate": hr,
                "mean": hs / hr, "variance": hs / (hr * hr),
                "mc_interval_90": [_quantile(h_rates, .05), _quantile(h_rates, .95)]},
            "away_scoring_rate": {"family": "Gamma", "shape": ass, "rate": ar,
                "mean": ass / ar, "variance": ass / (ar * ar),
                "mc_interval_90": [_quantile(a_rates, .05), _quantile(a_rates, .95)]},
        },
        "predictive_scores": {
            "home_goals_interval_90": [_quantile(h_scores, .05), _quantile(h_scores, .95)],
            "away_goals_interval_90": [_quantile(a_scores, .05), _quantile(a_scores, .95)],
            "scoreline_probabilities": {k: v / simulations for k, v in sorted(score_counts.items())},
        },
        "diagnostic_1x2": probs,
        "monte_carlo": {"rng": "python.random.MT19937", "seed": seed,
            "attempted": simulations, "accepted": simulations, "rejected": 0,
            "mcse": mcse, "max_mcse": max(mcse.values())},
        "training_sample": {"home_matches": len(home_goals_for), "away_matches": len(away_goals_for),
            "home_goals": sum(home_goals_for), "away_goals": sum(away_goals_for)},
    }
