"""AMD257 -> native 1X2 pipeline using explicitly estimated goal rates.

Only full-time scores are consumed. Estimates are empirical shrinkage estimates,
not verified xG, chance-quality, player, coach, injury or tactical facts.
Run1 and Run2-L use separate samples and separate parameter construction.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contract58321_football_data_adapter import ProviderError, fetch_team_matches
from contract58321_openligadb import fetch_league_matches, team_form, resolve_team_names
from contract58321_native import RunConfig, execute_pair, monte_carlo
from contract58321_historical_engine import (build_historical_features, open_append_only_store, append_matches, load_archived_matches)


def _rate(goals: list[int]) -> dict[str, Any]:
    if len(goals) < 5:
        raise ValueError("at least five matches are required for an estimated rate")
    # Gamma-Poisson shrinkage: Gamma(shape=0.5, rate=0.5), prior mean 1 goal/match.
    # Posterior mean = (observed goals + 0.5) / (matches + 0.5).
    n = len(goals)
    total = sum(goals)
    estimate = (total + 0.5) / (n + 0.5)
    return {
        "value": round(estimate, 8),
        "status": "ESTIMATED",
        "sample_size": n,
        "observed_goals": total,
        "raw_goals_per_match": round(total / n, 8),
        "method": "Gamma-Poisson posterior mean; prior Gamma(shape=0.5, rate=0.5)",
        "uncertainty": "sampling uncertainty retained; posterior variance=(total+0.5)/(n+0.5)^2",
        "posterior_variance": round((total + 0.5) / ((n + 0.5) ** 2), 8),
    }


def _expected_goals(attacking: list[dict[str, Any]],
                    defending: list[dict[str, Any]],
                    historical_attack: dict[str, Any] | None = None,
                    historical_defence: dict[str, Any] | None = None) -> dict[str, Any]:
    attack = _rate([int(x["goals_for"]) for x in attacking])
    concession = _rate([int(x["goals_against"]) for x in defending])
    # Geometric blend keeps attack and opponent concession as separate inputs.
    value = (attack["value"] * concession["value"]) ** 0.5
    hist = {"status": "UNKNOWN", "weight": 0.0, "attack_index": None,
            "opponent_defence_concession_index": None}
    if historical_attack and historical_defence:
        na = int(historical_attack.get("matches") or 0)
        nd = int(historical_defence.get("matches") or 0)
        if na > 0 and nd > 0:
            w = min(0.35, 0.35 * min(na / (na + 10.0), nd / (nd + 10.0)))
            ai = float(historical_attack["opponent_adjusted_attack_index"])
            di = float(historical_defence["opponent_adjusted_defence_concession_index"])
            value *= (max(0.4, min(2.5, ai)) ** w) * (max(0.4, min(2.5, di)) ** w)
            hist = {"status": "ESTIMATED_FROM_REAL_MATCH_RESULTS", "weight": round(w, 6),
                    "attack_index": ai, "opponent_defence_concession_index": di,
                    "matches_attack_team": na, "matches_defending_team": nd}
    return {
        "lambda": round(value, 8),
        "historical_opponent_adjustment": hist,
        "status": "ESTIMATED",
        "method": "sqrt(Gamma-Poisson attack rate * Gamma-Poisson opponent concession rate)",
        "attack_component": attack,
        "opponent_concession_component": concession,
        "limitations": ["no opponent-strength adjustment", "no xG/chance-quality data",
                       "no home-advantage coefficient", "results-only estimator"],
    }


def _hard_zero_mc(mc: dict[str, Any], removed_class: str) -> dict[str, Any]:
    """Report Run2-L Monte Carlo both before and after the frozen Run1 Hard-Zero."""
    if removed_class not in ("1", "X", "2"):
        raise ValueError("removed class must be 1/X/2")
    counts = mc["counts"]
    retained = [key for key in ("1", "X", "2") if key != removed_class]
    denominator = sum(int(counts[key]) for key in retained)
    if denominator <= 0:
        raise ArithmeticError("Run2-L Monte Carlo has no retained outcomes after Hard-Zero")
    conditional_counts = {key: (int(counts[key]) if key in retained else 0)
                          for key in ("1", "X", "2")}
    conditional = {key: conditional_counts[key] / denominator for key in ("1", "X", "2")}
    return {
        "unconditional": mc,
        "hard_zero_removed_class": removed_class,
        "retained_attempts": denominator,
        "conditional_counts": conditional_counts,
        "conditional_probabilities": conditional,
        "conditional_mcse": {
            key: ((conditional[key] * (1.0 - conditional[key]) / denominator) ** 0.5)
            if key in retained else 0.0 for key in ("1", "X", "2")
        },
        "status": "EXECUTED_CONDITIONAL_MONTE_CARLO",
    }


def run_pipeline(home_team_id: int, away_team_id: int, kickoff_utc: str,
                 token: str | None = None, mc_samples: int = 1_000_000,
                 provider: str = "football-data", league_shortcut: str | None = None,
                 season: int | None = None,
                 snapshot_override: dict[str, Any] | None = None,
                 allow_partial_non_t10: bool = False) -> dict[str, Any]:
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None:
        raise ValueError("kickoff_utc must be timezone-aware")
    kickoff = kickoff.astimezone(timezone.utc)
    cutoff = kickoff.timestamp() - 600
    if provider == "openligadb":
        if not league_shortcut or season is None:
            raise ValueError("OpenLigaDB requires --league-shortcut and --season")
        snapshot = snapshot_override if snapshot_override is not None else fetch_league_matches(league_shortcut, season)
        retrieved = datetime.fromisoformat(snapshot["retrieved_at_utc"].replace("Z", "+00:00"))
        if retrieved.tzinfo is None:
            raise ProviderError("OpenLigaDB retrieval timestamp is not timezone-aware")
        # T-10 remains a strict eligibility gate. The additive fallback may
        # execute a clearly PARTIAL results-only baseline when a fresh snapshot
        # was captured before kickoff but outside the exact T-10 ±2s window.
        # Such evidence is never relabelled as T-10 and never enters a REAL_MATCH
        # four-engine acceptance claim.
        t10_delta_seconds = abs(retrieved.timestamp() - cutoff)
        if t10_delta_seconds <= 2.0:
            t10_capture_status = "VALIDATED_WITHIN_2S"
        elif allow_partial_non_t10 and retrieved.timestamp() < kickoff.timestamp():
            t10_capture_status = "NOT_CAPTURED_PARTIAL_PREKICKOFF"
        else:
            raise ProviderError(
                f"OpenLigaDB capture is {t10_delta_seconds:.3f}s from T-10; "
                "strict capture window is ±2s; partial fallback is "
                "disabled or capture is not pre-kickoff"
            )
        home = team_form(snapshot, home_team_id, kickoff.isoformat())
        away = team_form(snapshot, away_team_id, kickoff.isoformat())
        source_rows = [snapshot]
    elif provider == "football-data":
        home = fetch_team_matches(home_team_id, kickoff.isoformat(), token=token)
        away = fetch_team_matches(away_team_id, kickoff.isoformat(), token=token)
        source_rows = [home["source"], away["source"]]
        # football-data.org enforces the T-10 cutoff in its adapter, but it does
        # not provide an exact stadium-local T-10 snapshot. Keep that distinction
        # explicit and avoid the former unbound-variable crash in result assembly.
        source_times = [datetime.fromisoformat(x["retrieved_at"].replace("Z", "+00:00"))
                        for x in source_rows]
        if any(x.tzinfo is None for x in source_times):
            raise ProviderError("football-data source retrieval timestamp is not timezone-aware")
        retrieved = max(source_times).astimezone(timezone.utc)
        if retrieved.timestamp() > cutoff:
            raise ProviderError("football-data evidence was retrieved after T-10 cutoff")
        t10_capture_status = "NOT_CAPTURED_PARTIAL_PRE_T10"
    else:
        raise ValueError("provider must be 'openligadb' or 'football-data'")
    # AMD258: consult the append-only archive first. Fetch only league-seasons
    # missing from that archive; H2H is never a prerequisite.
    history_storage = {"status": "NOT_PERSISTED_ARCHIVE_PATH_UNCONFIGURED"}
    historical_sources = []
    history_rows = []
    archive_db = None
    archive_path = os.getenv("CONTRACT58321_HISTORY_DB")
    try:
        if archive_path:
            archive_db = open_append_only_store(archive_path)
            history_rows = load_archived_matches(archive_db)
            history_storage = {"status": "ARCHIVE_PATH_CONFIGURED_DURABILITY_UNVERIFIED",
                               "path_configured": True,
                               "archived_record_versions": len(history_rows)}
        if provider == "openligadb":
            current_rows = list(snapshot.get("matches", []))
            if archive_db:
                current_write = append_matches(archive_db, current_rows)
                history_rows = load_archived_matches(archive_db)
                history_storage.update(current_write)
            else:
                history_rows.extend(current_rows)
            historical_sources.append({"season": season, "url": snapshot.get("source_url"),
                                       "retrieved_at_utc": snapshot.get("retrieved_at_utc")})
            existing_seasons = {int(r["season"]) for r in history_rows
                                if r.get("season") is not None
                                and (r.get("league_shortcut") in (None, league_shortcut))}
            for prior_season in (season - 1, season - 2):
                if prior_season in existing_seasons:
                    historical_sources.append({"season": prior_season, "status": "LOADED_FROM_ARCHIVE"})
                    continue
                try:
                    prior = fetch_league_matches(league_shortcut, prior_season)
                    prior_rows = list(prior.get("matches", []))
                    history_rows.extend(prior_rows)
                    if archive_db:
                        append_matches(archive_db, prior_rows)
                    historical_sources.append({"season": prior_season, "url": prior.get("source_url"),
                                               "retrieved_at_utc": prior.get("retrieved_at_utc")})
                except Exception as exc:
                    historical_sources.append({"season": prior_season, "status": "UNAVAILABLE",
                                               "error_type": type(exc).__name__})
            if archive_db:
                history_rows = load_archived_matches(archive_db)
            historical = build_historical_features(
                history_rows, home_team_id, away_team_id, kickoff.isoformat())
            historical["storage"] = history_storage
            historical["source_seasons"] = historical_sources
        else:
            historical = {
                "engine": "AMD258_HISTORICAL_DYNAMIC_OPPONENT_AND_PLAYER_CONTEXT",
                "status": "UNKNOWN_NO_LEAGUE_WIDE_OPPONENT_HISTORY",
                "match_count": 0, "teams": {}, "coverage": {"head_to_head_required": False},
                "storage": history_storage,
                "limitations": ["team-only results feed cannot reconstruct league-wide opponent ratings"]
            }
    finally:
        if archive_db:
            archive_db.close()
    hist_home = historical.get("teams", {}).get("home", {})
    hist_away = historical.get("teams", {}).get("away", {})
    # Run1 uses independent all-venue recent form; Run2-L uses venue-specific samples.
    h1, a1 = home["all_recent"][:10], away["all_recent"][:10]
    h2, a2 = home["home_recent"][:5], away["away_recent"][:5]
    if min(len(h1), len(a1), len(h2), len(a2)) < 5:
        raise ProviderError(
            f"insufficient eligible sample: R1 home={len(h1)} away={len(a1)}; "
            f"R2-L home-home={len(h2)} away-away={len(a2)}"
        )

    r1_home = _expected_goals(h1, a1, hist_home, hist_away)
    r1_away = _expected_goals(a1, h1, hist_away, hist_home)
    r2_home = _expected_goals(h2, a2, hist_home, hist_away)
    r2_away = _expected_goals(a2, h2, hist_away, hist_home)

    cfg1 = RunConfig(r1_home["lambda"], r1_away["lambda"], seed=58321,
                     samples=mc_samples, kickoff_utc=kickoff.isoformat())
    cfg2 = RunConfig(r2_home["lambda"], r2_away["lambda"], seed=58322,
                     samples=mc_samples, kickoff_utc=kickoff.isoformat())
    pair = execute_pair(cfg1, cfg2)
    # MC diagnostics are executed independently for both configurations.
    mc1 = monte_carlo(cfg1)
    mc2 = monte_carlo(cfg2)
    run2l_selected = pair["run1"]["selected"]
    mc2_hard_zero = _hard_zero_mc(mc2, run2l_selected)

    return {
        "contract": "58321",
        "amendment": "AMD257",
        "status": ("EXECUTED_ESTIMATED_RESULTS_ONLY" if t10_capture_status == "VALIDATED_WITHIN_2S" else "EXECUTED_PARTIAL_RESULTS_ONLY"),
        "retrieved_at_utc": retrieved.isoformat(),
        "t10_cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),
        "fixture": {"home_team_id": home_team_id, "away_team_id": away_team_id,
                    "kickoff_utc": kickoff.isoformat()},
        "sources": source_rows,
        "samples": {"run1_home_recent": h1, "run1_away_recent": a1,
                    "run2l_home_home": h2, "run2l_away_away": a2},
        "historical_dynamic_engine": historical,
        "estimated_parameters": {
            "run1": {"home_lambda": r1_home, "away_lambda": r1_away},
            "run2l": {"home_lambda": r2_home, "away_lambda": r2_away},
        },
        "native_execution": pair,
        "monte_carlo": {"run1": mc1, "run2l": mc2_hard_zero},
        "not_observed": {
            "xg_and_chance_quality": "UNKNOWN",
            "lineups_player_minutes_injuries": "UNKNOWN",
            "coach_regime_tactics_and_substitutions": "UNKNOWN",
            "set_pieces_and_event_chains": "UNKNOWN",
            "opponent_quality_adjustment": ("EXECUTED_ESTIMATED" if historical.get("match_count", 0) else "UNKNOWN"),
            "exact_stadium_t10_capture": "NOT_CAPTURED",
            "t10_capture_gate": t10_capture_status,
            "provider_scope": "OPENLIGADB_RESULTS_FIXTURES_ONLY" if provider == "openligadb" else "FOOTBALL_DATA_RESULTS_ONLY",
            "four_engine_full_tactical_consensus": "NOT_EXECUTED",
            "empirical_calibration": "NOT_ESTABLISHED",
        },
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
        "warning": "Executable score-based baseline with estimated goal rates; not a calibrated or full tactical prediction.",
    }



def run_pipeline_by_names(home_name: str, away_name: str, league_shortcut: str,
                          season: int, kickoff_utc: str | None = None,
                          mc_samples: int = 1_000_000,
                          allow_partial_non_t10: bool = False) -> dict[str, Any]:
    """Resolve names and execute AMD257 from one provenance-preserving snapshot."""
    snapshot = fetch_league_matches(league_shortcut, season)
    resolved = resolve_team_names(snapshot, home_name, away_name)
    if kickoff_utc is None or not str(kickoff_utc).strip():
        now = datetime.now(timezone.utc)
        candidates = []
        for match in snapshot.get("matches", []):
            if (match.get("home_team", {}).get("id") == resolved["home_team"]["id"]
                and match.get("away_team", {}).get("id") == resolved["away_team"]["id"]
                and match.get("kickoff")):
                dt = datetime.fromisoformat(match["kickoff"].replace("Z", "+00:00"))
                if dt.tzinfo is not None and dt > now and not match.get("finished"):
                    candidates.append((dt, match))
        if not candidates:
            raise ProviderError("No future fixture found for the exact home/away pairing in this league-season snapshot")
        kickoff_dt, fixture = min(candidates, key=lambda x: x[0])
        kickoff_utc = kickoff_dt.astimezone(timezone.utc).isoformat()
    else:
        kickoff_dt = datetime.fromisoformat(str(kickoff_utc).replace("Z", "+00:00"))
        if kickoff_dt.tzinfo is None:
            raise ValueError("kickoff_utc must be timezone-aware")
        kickoff_dt = kickoff_dt.astimezone(timezone.utc)
        matching = []
        for match in snapshot.get("matches", []):
            if (match.get("home_team", {}).get("id") == resolved["home_team"]["id"]
                and match.get("away_team", {}).get("id") == resolved["away_team"]["id"]
                and match.get("kickoff")):
                dt = datetime.fromisoformat(match["kickoff"].replace("Z", "+00:00"))
                if dt.tzinfo is not None and abs((dt.astimezone(timezone.utc) - kickoff_dt).total_seconds()) <= 60:
                    matching.append(match)
        if len(matching) != 1:
            raise ProviderError("Supplied kickoff does not uniquely match the exact home/away fixture in the selected league-season snapshot")
        fixture = matching[0]
    result = run_pipeline(
        resolved["home_team"]["id"], resolved["away_team"]["id"], kickoff_utc,
        mc_samples=mc_samples, provider="openligadb", league_shortcut=league_shortcut,
        season=season, snapshot_override=snapshot,
        allow_partial_non_t10=allow_partial_non_t10)
    result["fixture"]["home_team_name"] = resolved["home_team"]["name"]
    result["fixture"]["away_team_name"] = resolved["away_team"]["name"]
    if fixture is not None:
        result["fixture"]["match_id"] = fixture.get("match_id")
        result["fixture"]["competition"] = fixture.get("league")
        result["fixture"]["stadium_timezone_id"] = fixture.get("timezone_id")
    result["team_name_resolution"] = resolved
    return result


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="data/amd257/prediction.json")
    p.add_argument("--mc-samples", type=int, default=1_000_000)
    p.add_argument("--kickoff-utc", default=os.getenv("KICKOFF_UTC"))
    p.add_argument("--allow-partial-non-t10", action="store_true",
                   help="execute a labelled PARTIAL results-only estimate when the source capture is pre-kickoff but not exact T-10")
    p.add_argument("--provider", choices=("openligadb", "football-data"), default=os.getenv("AMD257_PROVIDER", "openligadb"))
    p.add_argument("--league-shortcut", default=os.getenv("OPENLIGADB_LEAGUE", "bl1"))
    p.add_argument("--season", type=int, default=int(os.getenv("OPENLIGADB_SEASON", "2026")))
    p.add_argument("--home-team-name", default=os.getenv("HOME_TEAM_NAME"))
    p.add_argument("--away-team-name", default=os.getenv("AWAY_TEAM_NAME"))
    a = p.parse_args()
    token = os.getenv("FOOTBALL_DATA_TOKEN")
    kickoff_arg = a.kickoff_utc.strip() if isinstance(a.kickoff_utc, str) else a.kickoff_utc
    kickoff_arg = kickoff_arg or None
    required = [os.getenv("HOME_TEAM_ID"), os.getenv("AWAY_TEAM_ID"), kickoff_arg]
    names_mode = bool(a.home_team_name and a.away_team_name and a.provider == "openligadb")
    if (a.provider == "football-data" and not token) or (not names_mode and any(x is None for x in required)):
        result = {"contract": "58321", "status": "PARTIAL_CONFIGURATION_REQUIRED",
                  "missing": [name for name, value in [
                      ("FOOTBALL_DATA_TOKEN" if a.provider == "football-data" else "provider_credentials", token or "not_required"), ("HOME_TEAM_ID", required[0]),
                      ("AWAY_TEAM_ID", required[1]), ("KICKOFF_UTC", required[2])]
                      if not value],
                  "note": "No prediction fabricated; configure free provider credentials and fixture variables."}
        exit_code = 2
    else:
        try:
            if names_mode:
                result = run_pipeline_by_names(a.home_team_name, a.away_team_name,
                    a.league_shortcut, a.season, kickoff_utc=required[2], mc_samples=a.mc_samples,
                    allow_partial_non_t10=a.allow_partial_non_t10)
            else:
                result = run_pipeline(int(required[0]), int(required[1]), required[2],
                                      token=token, mc_samples=a.mc_samples, provider=a.provider,
                                      league_shortcut=a.league_shortcut, season=a.season,
                                      allow_partial_non_t10=a.allow_partial_non_t10)
            exit_code = 0
        except Exception as exc:
            result = {"contract": "58321", "status": "PARTIAL_DATA_OR_TIMING",
                      "error_type": type(exc).__name__, "reason": str(exc)}
            exit_code = 2
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "output": str(out)}))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
