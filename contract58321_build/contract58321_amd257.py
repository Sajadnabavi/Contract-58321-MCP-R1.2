"""AMD257 free-tier evidence acquisition and transparent form analytics.

This module is intentionally results-only. It does not manufacture xG, lineups,
player availability/minutes, coach tactics, event chains, or a T-10 snapshot.
It emits PARTIAL until the separate AMD255/engine evidence gates can be met.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contract58321_football_data_adapter import (
    ProviderError, fetch_team_matches,
)


def _utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("kickoff_utc must be timezone-aware ISO-8601")
    return parsed.astimezone(timezone.utc)


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if len(rows) < 5:
        raise ValueError("at least five eligible matches are required")
    n = len(rows)
    wins = sum(r["result"] == "W" for r in rows)
    draws = sum(r["result"] == "D" for r in rows)
    losses = sum(r["result"] == "L" for r in rows)
    gf = sum(int(r["goals_for"]) for r in rows)
    ga = sum(int(r["goals_against"]) for r in rows)
    return {
        "sample_size": n,
        "wins": wins, "draws": draws, "losses": losses,
        "points_per_match": round((3 * wins + draws) / n, 6),
        "goals_for_per_match": round(gf / n, 6),
        "goals_against_per_match": round(ga / n, 6),
        "goal_difference_per_match": round((gf - ga) / n, 6),
        "clean_sheet_rate": round(sum(int(r["goals_against"]) == 0 for r in rows) / n, 6),
        "failed_to_score_rate": round(sum(int(r["goals_for"]) == 0 for r in rows) / n, 6),
        "derivation": "direct arithmetic over the listed REAL full-time results; no opponent-strength adjustment",
        "status": "VERIFIED_DERIVED",
    }


def build_snapshot(home_team_id: int, away_team_id: int, kickoff_utc: str,
                   token: str | None = None) -> dict[str, Any]:
    kickoff = _utc(kickoff_utc)
    acquired_at = datetime.now(timezone.utc)
    cutoff = kickoff.timestamp() - 600
    if acquired_at.timestamp() > cutoff:
        raise ProviderError("AMD257 acquisition missed exact T-10 eligibility; no post-cutoff retrieval")
    home = fetch_team_matches(home_team_id, kickoff_utc, token=token)
    away = fetch_team_matches(away_team_id, kickoff_utc, token=token)
    home_rows = home["home_recent"][:5]
    away_rows = away["away_recent"][:5]
    if len(home_rows) < 5:
        raise ProviderError(f"home side has {len(home_rows)}/5 eligible home matches")
    if len(away_rows) < 5:
        raise ProviderError(f"away side has {len(away_rows)}/5 eligible away matches")
    return {
        "contract": "58321",
        "amendment": "AMD257",
        "status": "PARTIAL_RESULTS_FORM_ACQUIRED",
        "mode": "REAL_PREMATCH_RESULTS_ONLY",
        "fixture": {
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "kickoff_utc": kickoff.isoformat(),
            "t10_cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),
        },
        "retrieved_at": acquired_at.isoformat(),
        "provider": "football-data.org v4",
        "source_ledger": [home["source"], away["source"]],
        "run2l_samples": {
            "home_team_home": home_rows,
            "away_team_away": away_rows,
        },
        "derived_metrics": {
            "home_team_home": _metrics(home_rows),
            "away_team_away": _metrics(away_rows),
        },
        "not_available_or_not_derived": {
            "opponent_quality_adjustment": "UNKNOWN",
            "xg_and_chance_quality": "UNKNOWN",
            "lineups_and_player_minutes": "UNKNOWN",
            "injuries_and_availability": "UNKNOWN",
            "coach_regime_and_tactics": "UNKNOWN",
            "event_chains_and_set_pieces": "UNKNOWN",
            "stadium_t10_snapshot": "NOT_CAPTURED",
            "four_engine_numeric_payloads": "NOT_BUILT",
            "run1_independent_sample": "NOT_BUILT",
        },
        "execution_gate": "NOT_EXECUTED",
        "reason": "Results-only form is insufficient for the complete AMD255 evidence manifest and four-engine input lineage.",
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
    }


def blocked_snapshot(reason: str) -> dict[str, Any]:
    return {
        "contract": "58321", "amendment": "AMD257",
        "status": "BLOCKED", "execution_gate": "NOT_EXECUTED",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "missing_inputs": [
            "FOOTBALL_DATA_TOKEN GitHub Actions secret",
            "HOME_TEAM_ID repository variable",
            "AWAY_TEAM_ID repository variable",
            "KICKOFF_UTC repository variable (timezone-aware ISO-8601)",
        ],
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="amd257_snapshot.json")
    args = parser.parse_args()
    token = os.getenv("FOOTBALL_DATA_TOKEN")
    home_id = os.getenv("HOME_TEAM_ID")
    away_id = os.getenv("AWAY_TEAM_ID")
    kickoff = os.getenv("KICKOFF_UTC")
    if not token or not home_id or not away_id or not kickoff:
        result = blocked_snapshot("Required provider token or fixture variables are absent; no data was fabricated.")
    else:
        try:
            result = build_snapshot(int(home_id), int(away_id), kickoff, token)
        except Exception as exc:
            result = blocked_snapshot(f"{type(exc).__name__}: {exc}")
            result["missing_inputs"] = []
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "execution_gate": result["execution_gate"], "output": args.output}))
    return 0 if result["status"] in {"PARTIAL_RESULTS_FORM_ACQUIRED", "BLOCKED"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
