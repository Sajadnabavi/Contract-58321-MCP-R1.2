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
from contract58321_dna import build_dna_package, apply_dna_coefficients
from contract58321_opponent_strength import (
    attach_opponent_strength, strength_sample_summary,
    team_form_strength_summary, asof_league_context,
)
from contract58321_strength_draw_audit import goal_timeline_metrics
from contract58321_chronological_calibration import (
    load_history_matches, build_fixture_features, predict_candidate,
)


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
                    defending: list[dict[str, Any]]) -> dict[str, Any]:
    attack = _rate([int(x["goals_for"]) for x in attacking])
    concession = _rate([int(x["goals_against"]) for x in defending])
    # Geometric blend keeps attack and opponent concession as separate inputs.
    value = (attack["value"] * concession["value"]) ** 0.5
    return {
        "lambda": round(value, 8),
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
    retained_selected = max(retained, key=lambda key: (conditional[key], key == "X"))
    return {
        "unconditional": mc,
        "hard_zero_removed_class": removed_class,
        "conditional_selected_class": retained_selected,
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
                 allow_partial_non_t10: bool = True) -> dict[str, Any]:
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
        # OpenLigaDB's own adapter contract says retrieved_at_utc is the
        # completed HTTP-response time, NOT a stadium-local immutable T-10
        # snapshot. Even a coincidental timestamp exactly at kickoff-10m is
        # insufficient: it does not attest the stadium timezone, raw snapshot
        # identity, or immutable payload. Never promote it to T-10.
        t10_delta_seconds = abs(retrieved.timestamp() - cutoff)
        if retrieved.timestamp() > cutoff:
            raise ProviderError(
                "OpenLigaDB response completed after the T-10 eligibility cutoff; "
                "post-cutoff evidence is ineligible even for a partial forecast"
            )
        if not allow_partial_non_t10:
            raise ProviderError(
                f"OpenLigaDB strict capture window cannot prove an exact stadium-local T-10 snapshot "
                f"(response timestamp delta={t10_delta_seconds:.3f}s); strict T-10 mode is unavailable"
            )
        t10_capture_status = "NOT_CAPTURED_PARTIAL_PRE_T10"
        history_matches = load_history_matches(
            Path(__file__).resolve().parent / "data" / "openligadb",
            league_shortcut, snapshot)
        history_snapshot = dict(snapshot)
        history_snapshot["matches"] = history_matches
        history_snapshot["match_count"] = len(history_matches)
        home = team_form(history_snapshot, home_team_id, kickoff.isoformat())
        away = team_form(history_snapshot, away_team_id, kickoff.isoformat())
        source_rows = [snapshot]
        history_seasons = sorted({int(m.get("season") or m.get("leagueSeason"))
                                  for m in history_matches
                                  if m.get("season") or m.get("leagueSeason")})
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
    # Run1 uses independent all-venue recent form; Run2-L uses venue-specific samples.
    # Contract samples: Run1 is the five latest all-venue matches; Run2-L
    # independently reacquires five home-only / away-only matches.
    h1, a1 = home["all_recent"][:5], away["all_recent"][:5]
    h2, a2 = home["home_recent"][:5], away["away_recent"][:5]
    if provider == "openligadb":
        h1 = attach_opponent_strength(snapshot, h1)
        a1 = attach_opponent_strength(snapshot, a1)
        h2 = attach_opponent_strength(snapshot, h2)
        a2 = attach_opponent_strength(snapshot, a2)
    else:
        for sample in (h1, a1, h2, a2):
            for row in sample:
                row.setdefault("opponent_strength", None)
                row.setdefault("opponent_strength_status", "UNKNOWN_PROVIDER_DID_NOT_SUPPLY_OPPONENT_ID_ASOF_TABLE")
    if min(len(h1), len(a1), len(h2), len(a2)) < 5:
        raise ProviderError(
            f"insufficient eligible sample: R1 home={len(h1)} away={len(a1)}; "
            f"R2-L home-home={len(h2)} away-away={len(a2)}"
        )

    r1_home = _expected_goals(h1, a1)
    r1_away = _expected_goals(a1, h1)
    r2_home = _expected_goals(h2, a2)
    r2_away = _expected_goals(a2, h2)

    amd272_run1_features = (
        build_fixture_features(history_matches, home_team_id, away_team_id,
                               kickoff.isoformat(), int(season), "RUN1")
        if provider == "openligadb" else None
    )
    amd272_run2l_features = (
        build_fixture_features(history_matches, home_team_id, away_team_id,
                               kickoff.isoformat(), int(season), "RUN2L")
        if provider == "openligadb" else None
    )
    registry_path = Path(__file__).resolve().parent / "data" / "amd272" / "calibration-candidate.json"
    try:
        calibration_registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        calibration_registry = None
    amd272_run1_candidate = (
        predict_candidate(calibration_registry, str(league_shortcut), "RUN1",
                          amd272_run1_features, kickoff.isoformat())
        if calibration_registry and amd272_run1_features else
        {"status": "BLOCKED_NO_FROZEN_CALIBRATION_REGISTRY"}
    )
    amd272_run2l_candidate = (
        predict_candidate(calibration_registry, str(league_shortcut), "RUN2L",
                          amd272_run2l_features, kickoff.isoformat())
        if calibration_registry and amd272_run2l_features else
        {"status": "BLOCKED_NO_FROZEN_CALIBRATION_REGISTRY"}
    )
    amd272_strength_draw = {
        "amendment": "AMD272",
        "historical_training_seasons_available": history_seasons if provider == "openligadb" else [],
        "run1_calibrated_results_only_candidate": amd272_run1_candidate,
        "run2l_calibrated_results_only_candidate": amd272_run2l_candidate,
        "run1_feature_coverage": "AVAILABLE" if amd272_run1_features else "UNKNOWN",
        "run2l_feature_coverage": "AVAILABLE" if amd272_run2l_features else "UNKNOWN",
        "league_home_advantage_context": (
            asof_league_context(history_snapshot.get("matches", []), kickoff.isoformat())
            if provider == "openligadb" else
            {"status":"UNKNOWN_PROVIDER_DID_NOT_SUPPLY_LEAGUE_MATCH_SNAPSHOT",
             "home_advantage_ratio":None}
        ),
        "run1": {
            "home_team_form_strength": team_form_strength_summary(h1),
            "away_team_form_strength": team_form_strength_summary(a1),
            "home_opponent_strength": strength_sample_summary(h1),
            "away_opponent_strength": strength_sample_summary(a1),
            "home_goal_timeline": goal_timeline_metrics(h1),
            "away_goal_timeline": goal_timeline_metrics(a1),
        },
        "run2l": {
            "home_team_form_strength": team_form_strength_summary(h2),
            "away_team_form_strength": team_form_strength_summary(a2),
            "home_opponent_strength": strength_sample_summary(h2),
            "away_opponent_strength": strength_sample_summary(a2),
            "home_goal_timeline": goal_timeline_metrics(h2),
            "away_goal_timeline": goal_timeline_metrics(a2),
        },
        "numeric_forecast_consumer": (
            "RUN1_AND_RUN2L_ROLLING_CANDIDATES_CONSUMED_DIAGNOSTIC_ONLY" if
            amd272_run1_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE" and
            amd272_run2l_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE"
            else "ONE_RUN_ROLLING_CANDIDATE_CONSUMED_DIAGNOSTIC_ONLY" if
            amd272_run1_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE" or
            amd272_run2l_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE"
            else "NOT_APPLIED_NO_ACCEPTED_FROZEN_REGISTRY"
        ),
        "home_advantage": "ASOF_LEAGUE_FEATURE_INCLUDED_IN_CANDIDATE_FEATURE_VECTOR_NOT_A_STANDALONE_UNCALIBRATED_MULTIPLIER",
        "lineup_player_coach_effects": "UNKNOWN_NOT_SUPPLIED_BY_RESULTS_PROVIDER",
        "release_status": "BLOCKED_DIAGNOSTICS_ONLY",
    }
    # AMD269: derive league/team DNA separately for each run. No forecast effect
    # is allowed unless a frozen chronological coefficient registry is supplied.
    league_matches = history_snapshot.get("matches", []) if provider == "openligadb" else []
    dna_package = build_dna_package(
        kickoff_utc=kickoff.isoformat(),
        run1_home=h1, run1_away=a1,
        run2l_home_home=h2, run2l_away_away=a2,
        league_matches=league_matches,
    )
    dna_run1 = apply_dna_coefficients(
        dna_package, "RUN1", r1_home["lambda"], r1_away["lambda"],
        registry=None, kickoff_utc=kickoff.isoformat())
    dna_run2l = apply_dna_coefficients(
        dna_package, "RUN2L", r2_home["lambda"], r2_away["lambda"],
        registry=None, kickoff_utc=kickoff.isoformat())
    # Registry is intentionally absent in the results-only production path.
    # Preserve base lambdas; never manufacture coefficients or neutral effects.
    cfg1 = RunConfig(dna_run1["adjusted_lambda"]["HOME"], dna_run1["adjusted_lambda"]["AWAY"], seed=58321,
                     samples=mc_samples, kickoff_utc=kickoff.isoformat())
    cfg2 = RunConfig(dna_run2l["adjusted_lambda"]["HOME"], dna_run2l["adjusted_lambda"]["AWAY"], seed=58322,
                     samples=mc_samples, kickoff_utc=kickoff.isoformat())
    pair = execute_pair(cfg1, cfg2)
    # MC diagnostics are executed independently for both configurations.
    mc1 = monte_carlo(cfg1)
    mc2 = monte_carlo(cfg2)
    # Freeze Run1's class, then select Run2-L independently from its own
    # exact conditional distribution after Hard-Zero.
    frozen_run1_class = pair["run1"]["selected"]
    mc2_hard_zero = _hard_zero_mc(mc2, frozen_run1_class)
    run2l_pre_hard_zero = pair["run2l"]["distribution"]
    run2l_conditional = pair["run2l"]["hard_zero"]["conditional"]
    run2l_selected_class = pair["run2l"]["hard_zero"]["selected"]
    # Independent raw Run2-L pick is distinct from its conditional Hard-Zero survivor.
    run2l_raw_selected_class = pair["run2l"].get("independent_selected")
    double_chance_union = list(dict.fromkeys([frozen_run1_class, run2l_selected_class]))

    return {
        "contract": "58321",
        "amendment": "AMD257",
        "status": "EXECUTED_PARTIAL_RESULTS_ONLY",
        "retrieved_at_utc": retrieved.isoformat(),
        "t10_cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),
        "fixture": {"home_team_id": home_team_id, "away_team_id": away_team_id,
                    "kickoff_utc": kickoff.isoformat()},
        "sources": source_rows,
        "historical_evidence": {
            "provider": "OpenLigaDB" if provider == "openligadb" else provider,
            "seasons_available": history_seasons if provider == "openligadb" else [],
            "match_rows_available": len(history_matches) if provider == "openligadb" else None,
            "lineage_policy": "Each match retains its own season-specific source URL and match ID.",
        },
        "samples": {"run1_home_recent": h1, "run1_away_recent": a1,
                    "run2l_home_home": h2, "run2l_away_away": a2},
        "estimated_parameters": {
            "run1": {"home_lambda": r1_home, "away_lambda": r1_away},
            "run2l": {"home_lambda": r2_home, "away_lambda": r2_away},
        },
        "amd272_strength_draw": amd272_strength_draw,
        "amd269_dna": {
            "feature_package": dna_package,
            "run1_numeric_mapping": dna_run1,
            "run2l_numeric_mapping": dna_run2l,
            "status": "FEATURES_DERIVED_EFFECTS_NOT_APPLIED_NO_VALIDATED_REGISTRY",
            "required_next_step": "chronological out-of-sample coefficient registry with frozen artifacts and independent Run1/Run2-L mappings",
        },
        "amd270_draw_state": {
            "status": "PARTIAL_GOAL_TIMELINE_FEATURES_WITH_CHANCE_METRICS_UNKNOWN",
            "required_inputs": ["five complete event timelines per team/run", "score-state before/after each goal", "verified match duration", "source/evidence IDs", "team/opponent identity"],
            "required_numeric_features": ["draw_persistence", "equalizer_access", "equalizer_conversion", "lead_protection", "draw_recovery", "late_equalizer_hazard", "score_state_transitions"],
            "forecast_effect_status": "NOT_APPLIED_NO_VALIDATED_COEFFICIENTS",
            "reason": "OpenLigaDB goal score-after-event timelines are audited where complete; chance access/conversion denominators, time-in-state and hazard exposure remain UNKNOWN. No unobserved values are imputed.",
        },
        "native_execution": pair,
        "forecast_classes": {
            "run1_selected_class": frozen_run1_class,
            "run2l_pre_hard_zero_vector": run2l_pre_hard_zero,
            "run2l_conditional_vector": run2l_conditional,
            "run2l_selected_class": run2l_selected_class,
            "run2l_independent_raw_selected_class": run2l_raw_selected_class,
            "run2l_hard_zero_conditional_selected_class": run2l_selected_class,
            "double_chance_union": double_chance_union,
            "selection_basis": "Run1 full-space 1/X/2 maximum; Run2-L independent full-space vector then frozen Run1 Hard-Zero then maximum retained conditional class",
            "authorization": "DIAGNOSTIC_ONLY_NOT_FULL_CONTRACT_EXECUTION",
        },
        "contract_release_gate": {
            "status": "BLOCKED_PARTIAL_BASELINE",
            "blocking_reasons": [
                "AMD257 is a results-only Poisson baseline, not the AMD263 sequential four-engine server-consumption pipeline",
                "player roles/minutes/availability and tactical/event features are not fully reconstructed and consumed",
                "independent Run1 and Run2-L acquisition/analysis/server consumption is not proven by this baseline",
                "exact stadium-local T-10 and 90-minutes-plus-stoppage scope are not established by this results-only provider path",
            ],
        },
        "monte_carlo": {"run1": mc1, "run2l": mc2_hard_zero},
        "not_observed": {
            "xg_and_chance_quality": "UNKNOWN",
            "lineups_player_minutes_injuries": "UNKNOWN",
            "coach_regime_tactics_and_substitutions": "UNKNOWN",
            "set_pieces_and_event_chains": "UNKNOWN",
            "opponent_quality_adjustment": "ASOF_OPPONENT_RATINGS_DERIVED; NUMERIC_EFFECT_ONLY_IF_FROZEN_CANDIDATE_REGISTRY_IS_APPLIED",
            "exact_stadium_t10_capture": "NOT_CAPTURED",
            "t10_capture_gate": t10_capture_status,
            "provider_scope": "OPENLIGADB_RESULTS_FIXTURES_ONLY" if provider == "openligadb" else "FOOTBALL_DATA_RESULTS_ONLY",
            "four_engine_full_tactical_consensus": "NOT_EXECUTED",
            "empirical_calibration": (
                "BOTH_RUNS_RESULTS_ONLY_CANDIDATE_APPLIED_NOT_FULL_RELEASE" if
                amd272_run1_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE" and
                amd272_run2l_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE"
                else "ONE_RUN_RESULTS_ONLY_CANDIDATE_APPLIED_OTHER_RUN_BLOCKED" if
                amd272_run1_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE" or
                amd272_run2l_candidate.get("status") == "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE"
                else "NOT_ESTABLISHED_NO_ACCEPTED_FROZEN_REGISTRY"
            ),
        },
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
        "warning": "Results-only Poisson outputs are diagnostics. AMD272 chronological candidates are separate and remain non-authorized until all contract evidence and release gates pass.",
    }




# AMD268: enforce the AMD249/AMD267 release boundary at every public AMD257 entry.
# The Poisson union remains available for audit only; it is not final Double Chance.
from contract58321_draw_release_gate import apply_draw_release_gate as _apply_amd268_draw_release_gate

_unrestricted_amd257_run_pipeline = run_pipeline

def run_pipeline(*args, **kwargs):
    return _apply_amd268_draw_release_gate(_unrestricted_amd257_run_pipeline(*args, **kwargs))

def run_pipeline_by_names(home_name: str, away_name: str, league_shortcut: str,
                          season: int, kickoff_utc: str | None = None,
                          mc_samples: int = 1_000_000,
                          allow_partial_non_t10: bool = True) -> dict[str, Any]:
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
    p.add_argument("--allow-partial-non-t10", dest="allow_partial_non_t10", action="store_true", default=True,
                   help="(default) execute a labelled PARTIAL results-only estimate when the source capture is pre-kickoff but not exact T-10")
    p.add_argument("--strict-t10", dest="allow_partial_non_t10", action="store_false",
                   help="require the strict T-10 capture window; use only for strict acceptance checks")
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
