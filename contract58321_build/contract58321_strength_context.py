"""AMD334: independent team-strength/context reconciliation audit.

This module deliberately does not alter goal rates or probabilities. It computes
transparent recent-form indicators for each independent run and blocks any claim
that a team-win secondary is strength/context-validated while opponent quality,
baseline strength and a validated home-advantage estimate are unavailable.
"""
from __future__ import annotations

from statistics import mean, pstdev
from typing import Any, Mapping, Sequence

CLASSES = ("1", "X", "2")


class StrengthContextError(ValueError):
    pass


def _profile(rows: Sequence[Mapping[str, Any]], *, run_id: str, side: str) -> dict[str, Any]:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or len(rows) < 5:
        return {
            "status": "BLOCKED_INSUFFICIENT_SAMPLE",
            "run_id": run_id,
            "side": side,
            "sample_size": len(rows) if isinstance(rows, Sequence) else 0,
            "required_sample": 5,
            "features": {},
            "match_ids": [],
        }
    gf, ga, ids, sources = [], [], [], []
    for row in rows:
        if not isinstance(row, Mapping):
            raise StrengthContextError("match row must be a mapping")
        try:
            scored, conceded = int(row["goals_for"]), int(row["goals_against"])
        except (KeyError, TypeError, ValueError) as exc:
            raise StrengthContextError("match row lacks valid full-time goals_for/goals_against") from exc
        if min(scored, conceded) < 0:
            raise StrengthContextError("negative score is invalid")
        gf.append(scored)
        ga.append(conceded)
        if row.get("match_id") is not None:
            ids.append(str(row["match_id"]))
        if row.get("source_id") is not None:
            sources.append(str(row["source_id"]))
        elif row.get("source_url") and row.get("match_id") is not None:
            # Native team-form rows expose source_url + match_id rather than source_id.
            sources.append(str(row["source_url"]) + "#match=" + str(row["match_id"]))
    n = len(gf)
    wins = sum(a > b for a, b in zip(gf, ga))
    draws = sum(a == b for a, b in zip(gf, ga))
    losses = n - wins - draws
    features = {
        "wins_rate": wins / n,
        "draw_rate": draws / n,
        "losses_rate": losses / n,
        "points_per_match": (3 * wins + draws) / n,
        "goals_for_per_match": mean(gf),
        "goals_against_per_match": mean(ga),
        "goal_difference_per_match": mean([a - b for a, b in zip(gf, ga)]),
        "scoring_variability_sd": pstdev(gf),
        "conceding_variability_sd": pstdev(ga),
    }
    return {
        "status": "VERIFIED_DERIVED" if len(ids) == n and len(sources) == n else "PARTIAL_SOURCE_LINEAGE",
        "run_id": run_id,
        "side": side,
        "sample_size": n,
        "required_sample": 5,
        "match_ids": ids,
        "source_ids": sources,
        "features": {key: round(float(value), 8) for key, value in features.items()},
        "method": "Descriptive metrics from the supplied, frozen run-specific completed-match window.",
        "uncertainty": "Finite-sample descriptive rates; not calibrated team-strength ratings.",
    }


def _run_audit(home_rows: Sequence[Mapping[str, Any]],
               away_rows: Sequence[Mapping[str, Any]], selected_class: str,
               run_id: str) -> dict[str, Any]:
    if selected_class not in CLASSES:
        raise StrengthContextError("selected_class must be 1/X/2")
    home = _profile(home_rows, run_id=run_id, side="HOME")
    away = _profile(away_rows, run_id=run_id, side="AWAY")
    complete = home["status"] == away["status"] == "VERIFIED_DERIVED"
    home_f, away_f = home["features"], away["features"]
    comparison = None
    candidate_side = {"1": "HOME", "2": "AWAY"}.get(selected_class)
    candidate_form_contradiction = None
    if complete:
        comparison = {
            key: round(home_f[key] - away_f[key], 8)
            for key in ("points_per_match", "goal_difference_per_match",
                        "goals_for_per_match", "goals_against_per_match")
        }
        if candidate_side == "HOME":
            candidate_form_contradiction = (
                home_f["points_per_match"] < away_f["points_per_match"]
                and home_f["goal_difference_per_match"] < away_f["goal_difference_per_match"]
            )
        elif candidate_side == "AWAY":
            candidate_form_contradiction = (
                away_f["points_per_match"] < home_f["points_per_match"]
                and away_f["goal_difference_per_match"] < home_f["goal_difference_per_match"]
            )
    return {
        "run_id": run_id,
        "selected_class": selected_class,
        "candidate_winner_side": candidate_side,
        "home": home,
        "away": away,
        "home_minus_away_recent_form": comparison,
        "candidate_is_weaker_on_both_recent_points_and_goal_difference": candidate_form_contradiction,
        "required_but_unavailable": [
            "opponent_quality_adjusted_form",
            "validated_baseline_or_season_strength",
            "validated_home_advantage_coefficient",
            "lineup_and_player_availability_impact",
        ],
        "status": "BLOCKED_UNVERIFIED_STRENGTH_CONTEXT",
        "forecast_probability_effect": "NOT_APPLIED",
        "selection_authorization": "DIAGNOSTIC_ONLY_NOT_STRENGTH_VALIDATED",
        "note": (
            "Recent form is descriptive only. A contradiction is a review flag, not an automatic reversal; "
            "unknown baseline strength or opponent quality must not be imputed."
        ),
    }


def reconcile_strength_context(*, run1_home: Sequence[Mapping[str, Any]],
                               run1_away: Sequence[Mapping[str, Any]],
                               run2l_home: Sequence[Mapping[str, Any]],
                               run2l_away: Sequence[Mapping[str, Any]],
                               run1_selected: str,
                               run2l_selected: str) -> dict[str, Any]:
    """Audit strength/context separately for Run1 and Run2-L without blending samples."""
    run1 = _run_audit(run1_home, run1_away, run1_selected, "RUN1")
    run2l = _run_audit(run2l_home, run2l_away, run2l_selected, "RUN2L")
    return {
        "amendment": "AMD334",
        "status": "BLOCKED_UNVERIFIED_STRENGTH_CONTEXT",
        "runs_independent": True,
        "probabilities_averaged": False,
        "probabilities_or_lambdas_changed": False,
        "run1": run1,
        "run2l": run2l,
        "consumer": "forecast secondary-selection authorization and evidence audit",
        "policy": "No team-win secondary may be described as strength/context-validated until both runs have verified opponent-adjusted form, baseline strength and home-advantage evidence.",
    }
