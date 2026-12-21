"""Free OpenLigaDB results-only feature builder for Contract 58321.

Builds auditable recent-form samples and explicitly estimated score-rate features.
It does not fabricate player, coach, xG, tactical, event-chain, or T-10 evidence.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from contract58321_openligadb import (
    fetch_league_matches, resolve_team_names, team_form,
)


class FeatureBuildError(ValueError):
    pass


def _utc(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise FeatureBuildError("kickoff_utc must be ISO-8601") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise FeatureBuildError("kickoff_utc must include a timezone")
    return dt.astimezone(timezone.utc)


def _metrics(rows: list[dict[str, Any]], *, minimum: int = 5) -> dict[str, Any]:
    if len(rows) < minimum:
        raise FeatureBuildError(f"minimum sample not met: {len(rows)}/{minimum}")
    n = len(rows)
    wins = sum(r["result"] == "W" for r in rows)
    draws = sum(r["result"] == "D" for r in rows)
    losses = sum(r["result"] == "L" for r in rows)
    gf = sum(int(r["goals_for"]) for r in rows)
    ga = sum(int(r["goals_against"]) for r in rows)
    posterior_for = (gf + 0.5) / (n + 0.5)
    posterior_against = (ga + 0.5) / (n + 0.5)
    return {
        "sample_size": n,
        "wins": wins, "draws": draws, "losses": losses,
        "points_per_match": round((3 * wins + draws) / n, 6),
        "goals_for_per_match": round(gf / n, 6),
        "goals_against_per_match": round(ga / n, 6),
        "goal_difference_per_match": round((gf - ga) / n, 6),
        "draw_rate": round(draws / n, 6),
        "clean_sheet_rate": round(sum(int(r["goals_against"]) == 0 for r in rows) / n, 6),
        "failed_to_score_rate": round(sum(int(r["goals_for"]) == 0 for r in rows) / n, 6),
        "estimated_scoring_rate": {
            "value": round(posterior_for, 8), "status": "ESTIMATED",
            "method": "Gamma-Poisson posterior mean; prior Gamma(0.5, 0.5)",
            "posterior_variance": round((gf + 0.5) / ((n + 0.5) ** 2), 8),
        },
        "estimated_conceding_rate": {
            "value": round(posterior_against, 8), "status": "ESTIMATED",
            "method": "Gamma-Poisson posterior mean; prior Gamma(0.5, 0.5)",
            "posterior_variance": round((ga + 0.5) / ((n + 0.5) ** 2), 8),
        },
        "status": "VERIFIED_DERIVED_FROM_REAL_PROVIDER_RESULTS",
        "limitations": ["no opponent-strength adjustment", "no xG or chance-quality data",
                        "no lineups, player minutes, injuries, coach or tactical observations"],
    }


def build_openligadb_features(home_name: str, away_name: str, league_shortcut: str,
                              season: int, kickoff_utc: str) -> dict[str, Any]:
    kickoff = _utc(kickoff_utc)
    snapshot = fetch_league_matches(league_shortcut, season)
    resolved = resolve_team_names(snapshot, home_name, away_name)
    home = team_form(snapshot, resolved["home_team"]["id"], kickoff.isoformat())
    away = team_form(snapshot, resolved["away_team"]["id"], kickoff.isoformat())

    # team_form already excludes unfinished and post-kickoff matches.
    home_home = [r for r in home["home_recent"] if _utc(r["date"]) < kickoff][:5]
    away_away = [r for r in away["away_recent"] if _utc(r["date"]) < kickoff][:5]
    home_all = [r for r in home["all_recent"] if _utc(r["date"]) < kickoff][:10]
    away_all = [r for r in away["all_recent"] if _utc(r["date"]) < kickoff][:10]
    if len(home_home) < 5 or len(away_away) < 5:
        raise FeatureBuildError(
            f"Run2-L sample incomplete: home-home={len(home_home)}/5, away-away={len(away_away)}/5"
        )
    if len(home_all) < 5 or len(away_all) < 5:
        raise FeatureBuildError(
            f"Run1 sample incomplete: home-all-venue={len(home_all)}/5, away-all-venue={len(away_all)}/5"
        )

    def rows_for_engine(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**r, "status": "REAL_PROVIDER_DATA",
                 "source_id": f"openligadb:{r['match_id']}",
                 "source_url": snapshot["source_url"]} for r in rows]

    return {
        "contract": "58321",
        "module": "FREE_OPENLIGADB_FEATURE_BUILDER",
        "status": "EXECUTED_PARTIAL_RESULTS_ONLY",
        "fixture": {
            "home_team": resolved["home_team"],
            "away_team": resolved["away_team"],
            "kickoff_utc": kickoff.isoformat(),
        },
        "source_ledger": [{
            "source_id": f"openligadb:{league_shortcut}:{season}",
            "provider": "OpenLigaDB",
            "url": snapshot["source_url"],
            "retrieved_at_utc": snapshot["retrieved_at_utc"],
            "license": snapshot["license"],
            "authentication": "NONE",
            "evidence_class": "REAL_PROVIDER_DATA",
            "capture_eligibility": "NOT_T10_SNAPSHOT",
        }],
        "samples": {
            "run1_home_recent": rows_for_engine(home_all),
            "run1_away_recent": rows_for_engine(away_all),
            "run2l_home_home": rows_for_engine(home_home),
            "run2l_away_away": rows_for_engine(away_away),
        },
        "derived_features": {
            "run1_home": _metrics(home_all),
            "run1_away": _metrics(away_all),
            "run2l_home_home": _metrics(home_home),
            "run2l_away_away": _metrics(away_away),
        },
        "engine_consumption": {
            "results_baseline_builder": "EXECUTED",
            "native_score_engine": "NOT_EXECUTED_BY_THIS_TOOL",
            "scoring_conceding_pathways": "NOT_EXECUTED_BY_THIS_TOOL",
            "event_player_coach_bench_runtime": "NOT_EXECUTED_MISSING_PLAYER_COACH_EVENT_DATA",
            "stateful_tactical_mc": "NOT_EXECUTED_MISSING_TACTICAL_EVENT_INPUTS",
        },
        "unknown_or_unavailable": {
            "xg_and_chance_quality": "UNKNOWN",
            "lineups_player_minutes_and_injuries": "UNKNOWN",
            "coach_regime_tactics_and_substitutions": "UNKNOWN",
            "set_pieces_and_event_chains": "UNKNOWN",
            "opponent_quality_adjustment": "UNKNOWN",
            "exact_stadium_t10_capture": "NOT_CAPTURED",
            "empirical_calibration": "NOT_ESTABLISHED",
        },
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
    }
