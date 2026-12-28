"""AMD284: evidence-first historical reconstruction fallback.

This adapter converts the public Open-Matchday result rows into four distinct
recent-history windows when primary API-Football windows are incomplete. It
never invents missing scores, event timelines, lineups, player availability,
or exact kickoff timestamps. Source rows remain REAL_PROVIDER_DATA; numerical
summaries are VERIFIED_DERIVED and posterior rates are EVIDENCE_BASED_ESTIMATE.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from contract58321_open_matchday import acquire_open_matchday_features


WINDOW_KEYS = (
    "run1_home_all_venue", "run1_away_all_venue",
    "run2l_home_home", "run2l_away_away",
)


def _as_match(row: dict[str, Any], team_id: int | None, team_name: str,
              venue: str | None) -> dict[str, Any]:
    row_venue = row.get("venue_for_team") or row.get("team_venue")
    return {
        "match_id": str(row.get("match_id")),
        "match_utc": row.get("date"),
        "date_precision": row.get("date_precision", "DAY_ONLY"),
        "team_id": team_id,
        "team_name": team_name,
        "venue": row_venue,
        "opponent": (row.get("away") if row_venue == "home" else row.get("home")),
        "goals_for": row.get("goals_for"),
        "goals_against": row.get("goals_against"),
        "result": row.get("result") or row.get("result_for_team"),
        "finished": True,
        "status": "REAL_PROVIDER_DATA",
        "source_id": row.get("source_id"),
        "source_url": row.get("source_url"),
        "source_match_id_type": row.get("match_id_type", "SOURCE_ROW_DERIVED"),
    }


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [r for r in rows if isinstance(r.get("goals_for"), int)
             and isinstance(r.get("goals_against"), int)
             and r.get("result") in {"W", "D", "L"}]
    if not valid:
        return {
            "status": "UNKNOWN_NO_VERIFIED_RESULT_ROWS", "sample_size": 0,
            "metrics": None, "uncertainty": "No numeric value is inferred without source results.",
        }
    n = len(valid)
    gf = sum(r["goals_for"] for r in valid)
    ga = sum(r["goals_against"] for r in valid)
    wins = sum(r["result"] == "W" for r in valid)
    draws = sum(r["result"] == "D" for r in valid)
    losses = sum(r["result"] == "L" for r in valid)
    # Jeffreys-like weak Gamma prior is disclosed; this is an estimate, not observed data.
    scoring = (gf + 0.5) / (n + 0.5)
    conceding = (ga + 0.5) / (n + 0.5)
    return {
        "status": "VERIFIED_DERIVED_FROM_REAL_PROVIDER_RESULTS",
        "evidence_class": "VERIFIED_DERIVED",
        "sample_size": n,
        "metrics": {
            "wins": wins, "draws": draws, "losses": losses,
            "points_per_match": round((3 * wins + draws) / n, 6),
            "goals_for_per_match": round(gf / n, 6),
            "goals_against_per_match": round(ga / n, 6),
            "goal_difference_per_match": round((gf - ga) / n, 6),
            "draw_rate": round(draws / n, 6),
            "clean_sheet_rate": round(sum(r["goals_against"] == 0 for r in valid) / n, 6),
            "failed_to_score_rate": round(sum(r["goals_for"] == 0 for r in valid) / n, 6),
        },
        "estimated_rates": {
            "scoring_per_match": round(scoring, 8),
            "conceding_per_match": round(conceding, 8),
            "evidence_class": "EVIDENCE_BASED_ESTIMATE",
            "method": "Gamma-Poisson posterior mean with disclosed Gamma(0.5, 0.5) prior",
            "posterior_variance_scoring": round((gf + 0.5) / ((n + 0.5) ** 2), 8),
            "posterior_variance_conceding": round((ga + 0.5) / ((n + 0.5) ** 2), 8),
        },
        "uncertainty": "Sample-size and day-only date precision limitations apply.",
    }


def reconstruct_history_from_open_matchday(
    *, competition_folder: str, season_code: str,
    home_team_name: str, away_team_name: str, kickoff_utc: str,
    home_team_id: int | None = None, away_team_id: int | None = None,
    timeout_seconds: float = 20.0,
) -> dict[str, Any]:
    """Build four source-bound windows from a keyless historical CSV provider."""
    acquired = acquire_open_matchday_features(
        competition_folder=competition_folder, season_code=season_code,
        home_team=home_team_name, away_team=away_team_name,
        kickoff_utc=kickoff_utc, timeout_seconds=timeout_seconds,
    )
    if acquired.get("status") not in {"EXECUTED", "EXECUTED_PARTIAL_LOW_SAMPLE"}:
        return {
            "contract": "58321", "module": "AMD284_EVIDENCE_BASED_HISTORY_RECONSTRUCTION",
            "status": "RECONSTRUCTION_SOURCE_UNAVAILABLE",
            "provider_result": acquired, "windows": {},
            "reconstruction": "NOT_POSSIBLE_WITHOUT_VERIFIED_HISTORICAL_ROWS",
        }

    r1h = (acquired.get("run1", {}).get("home", {}).get("matches") or [])
    r1a = (acquired.get("run1", {}).get("away", {}).get("matches") or [])
    r2h = acquired.get("run2_l", {}).get("home_last_5_home") or []
    r2a = acquired.get("run2_l", {}).get("away_last_5_away") or []
    raw = {
        "run1_home_all_venue": r1h[:5],
        "run1_away_all_venue": r1a[:5],
        "run2l_home_home": r2h[:5],
        "run2l_away_away": r2a[:5],
    }
    ids = {"run1_home_all_venue": home_team_id, "run1_away_all_venue": away_team_id,
           "run2l_home_home": home_team_id, "run2l_away_away": away_team_id}
    names = {"run1_home_all_venue": home_team_name, "run1_away_all_venue": away_team_name,
             "run2l_home_home": home_team_name, "run2l_away_away": away_team_name}
    windows: dict[str, Any] = {}
    for key in WINDOW_KEYS:
        matches = [_as_match(x, ids[key], names[key], None) for x in raw[key]]
        windows[key] = {
            "status": "VERIFIED_DERIVED" if matches else "UNKNOWN_NO_VERIFIED_MATCHES",
            "target": 5, "count": len(matches),
            "sample_quality": "TARGET_MET" if len(matches) >= 5 else
                "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY" if matches else "UNKNOWN",
            "matches": matches, "metrics": _summarize(matches),
            "source_id": acquired.get("source_id"),
            "source_url": acquired.get("source_url"),
            "evidence_class": "REAL_PROVIDER_DATA",
        }
    counts = {k: v["count"] for k, v in windows.items()}
    complete = all(v >= 5 for v in counts.values())
    any_rows = any(v > 0 for v in counts.values())
    return {
        "contract": "58321", "module": "AMD284_EVIDENCE_BASED_HISTORY_RECONSTRUCTION",
        "status": "RECONSTRUCTED_TARGET_MET" if complete else
            "RECONSTRUCTED_PARTIAL" if any_rows else "RECONSTRUCTION_NO_VERIFIED_ROWS",
        "fixture": acquired.get("identity"),
        "source_ledger": acquired.get("source_ledger", []),
        "windows": windows, "sample_counts": counts,
        "run1_run2l_independence": {
            "status": "SEPARATE_WINDOW_EXTRACTIONS_FROM_ONE_SHARED_SOURCE_SNAPSHOT",
            "warning": "Run1 and Run2-L are separately filtered windows, not independent provider acquisitions.",
        },
        "reconstruction_audit": {
            "method": "Extract real completed pre-kickoff team results; calculate W/D/L, goals, draw rates and posterior scoring/conceding estimates.",
            "raw_match_rows_preserved": True,
            "synthetic_matches_created": 0,
            "missing_scores_imputed": 0,
            "event_timeline_reconstructed": False,
            "lineups_or_absences_inferred": False,
            "exact_t10_claimed": False,
        },
        "unavailable_features": {
            "equalizer_access_and_conversion": "UNKNOWN_NO_EVENT_TIMELINE",
            "lead_protection_and_loss": "UNKNOWN_NO_EVENT_TIMELINE",
            "late_equalizer_hazard": "UNKNOWN_NO_EVENT_TIMELINE",
            "player_lineup_injury_coach_effects": "UNKNOWN_NOT_IN_SOURCE",
            "xg_and_chance_quality": "UNKNOWN_IF_NOT_PUBLISHED_IN_SOURCE",
            "opponent_quality_adjustment": "NOT_COMPUTED",
            "exact_stadium_local_t10": "NOT_CAPTURED",
        },
        "engine_consumption": {
            "numeric_scoreline_features": "BUILT_NOT_BOUND_TO_FOUR_ENGINES",
            "four_engine_execution": "NOT_EXECUTED",
            "prediction_release": "BLOCKED_PENDING_ENGINE_INPUT_BINDING_AND_CALIBRATION",
        },
        "provider_evidence": acquired,
    }
