"""AMD257 -> native 1X2 pipeline using explicitly estimated goal rates.

Only full-time scores are consumed. Estimates are empirical shrinkage estimates,
not verified xG, chance-quality, player, coach, injury or tactical facts.
Run1 and Run2-L use separate samples and separate parameter construction.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contract58321_football_data_adapter import ProviderError, fetch_team_matches
from contract58321_openligadb import fetch_league_matches, fetch_historical_league_seasons, team_form, resolve_team_names
from contract58321_native import RunConfig, execute_pair, monte_carlo
from contract58321_dna import build_dna_package, apply_dna_coefficients
from contract58321_historical_training import normalize_openligadb_matches, build_training_rows, train_both, TrainingError
from contract58321_historical_reconstruction import reconstruct_from_historical_snapshots
from contract58321_amd292_guards import late_draw_behavior_audit
from contract58321_amd305_historical_xg import collect_historical_xg_windows
from contract58321_football_data_live import collect_football_data_independent_windows
from contract58321_open_matchday import collect_open_matchday_independent_runs
from contract58321_strength_context import reconcile_strength_context


def _amd386_named_prediction_goal_crosscheck(snapshot: dict[str, Any],
                                             resolved: dict[str, Any],
                                             kickoff_utc: str) -> dict[str, Any]:
    """Run AMD384/385 on the five most recent OpenLigaDB goal sequences per team.

    This is an evidence audit attached to the named prediction path. It never
    authorizes a forecast by itself; downstream engine consumption is separate.
    """
    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        return {
            "status": "NOT_RUN_API_FOOTBALL_CREDENTIAL_UNAVAILABLE",
            "attempted_match_count": 0, "crosschecked_match_count": 0,
            "release_to_engine": False, "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "events_complete": False, "source_ledger": [],
        }
    try:
        cutoff = datetime.fromisoformat(str(kickoff_utc).replace("Z", "+00:00"))
        if cutoff.tzinfo is None or cutoff.utcoffset() is None:
            raise ValueError("kickoff_utc must be timezone-aware")
        cutoff = cutoff.astimezone(timezone.utc)
        teams = {str(resolved["home_team"]["id"]), str(resolved["away_team"]["id"])}
        per_team: dict[str, list[dict[str, Any]]] = {team: [] for team in teams}
        for match in snapshot.get("matches", []):
            if not isinstance(match, dict) or not match.get("finished"):
                continue
            try:
                match_time = datetime.fromisoformat(str(match.get("kickoff")).replace("Z", "+00:00"))
                if match_time.tzinfo is None or match_time.utcoffset() is None:
                    continue
                match_time = match_time.astimezone(timezone.utc)
            except Exception:
                continue
            if match_time >= cutoff or not isinstance(match.get("full_time_score"), dict):
                continue
            home_id = str((match.get("home_team") or {}).get("id"))
            away_id = str((match.get("away_team") or {}).get("id"))
            for team_id in teams.intersection({home_id, away_id}):
                per_team[team_id].append((match_time, match))
        selected: dict[str, dict[str, Any]] = {}
        for rows in per_team.values():
            rows.sort(key=lambda item: item[0], reverse=True)
            for _, match in rows[:5]:
                selected[str(match.get("match_id"))] = match
        if not selected:
            return {
                "status": "NO_ELIGIBLE_OPENLIGADB_HISTORY",
                "attempted_match_count": 0, "crosschecked_match_count": 0,
                "release_to_engine": False, "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
                "events_complete": False, "source_ledger": [],
            }
        from contract58321_evidence_acquisition import _crosscheck_openligadb_history_match
        outcomes = []
        ledger = []
        envelope_pairs = []
        for match in selected.values():
            outcome = _crosscheck_openligadb_history_match(
                raw_match=match, snapshot=snapshot, api_key=api_key,
                api_base_url=os.getenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io"),
            )
            outcomes.append({"match_id": str(match.get("match_id")),
                             "status": outcome.get("status", "UNKNOWN"),
                             "release_to_engine": bool(outcome.get("release_to_engine", False)),
                             "fixture_resolution": outcome.get("fixture_resolution")})
            ledger.extend(outcome.get("source_ledger", []))
            pair = outcome.get("amd387_envelope_pair")
            if isinstance(pair, dict) and pair.get("status") == "REAL_VALID_CROSSCHECKED":
                envelope_pairs.append((pair["primary"], pair["secondary"]))
        passed = sum(1 for item in outcomes if item["status"] == "REAL_VALID_CROSSCHECKED")
        # AMD387 builds its typed evidence from the original provider envelopes.
        # A diagnostic count or source ledger cannot substitute for those payloads.
        from contract58321_amd387_goal_evidence_bridge import bridge_fixture_pairs
        bridge_report = bridge_fixture_pairs(envelope_pairs)
        return {
            "status": "REAL_CROSSCHECKS_COMPLETED" if passed == len(outcomes) else "PARTIAL_OR_FAILED_CROSSCHECKS",
            "attempted_match_count": len(outcomes), "crosschecked_match_count": passed,
            "match_results": outcomes, "release_to_engine": False,
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY_UNTIL_ALL_FOUR_ENGINES_CONSUME_VALIDATED_FEATURES",
            "amd387_goal_evidence": bridge_report,
            "validated_goal_evidence_count": bridge_report.get("accepted_count", 0),
            "events_complete": False, "source_ledger": ledger,
            "scope": "GOAL_SEQUENCE_ONLY; other event classes remain UNKNOWN",
        }
    except Exception as exc:
        return {
            "status": "AMD386_NAMED_PATH_FAILED_CLOSED",
            "error_type": type(exc).__name__, "attempted_match_count": 0,
            "crosschecked_match_count": 0, "release_to_engine": False,
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY", "events_complete": False,
            "source_ledger": [],
        }


def _rate(goals: list[int]) -> dict[str, Any]:
    if len(goals) < 5:
        raise ValueError(
            f"AMD370 blocked rate estimation: at least five verified matches are required; received {len(goals)}"
        )
    # Gamma-Poisson shrinkage: Gamma(shape=0.5, rate=0.5), prior mean 1 goal/match.
    # Posterior mean = (observed goals + 0.5) / (matches + 0.5).
    n = len(goals)
    total = sum(goals)
    estimate = (total + 0.5) / (n + 0.5)
    return {
        "value": round(estimate, 8),
        "status": "ESTIMATED",
        "sample_size": n,
        "minimum_sample_target": 5,
        "sample_target_met": n >= 5,
        "low_sample_warning": ("fewer than five verified matches; uncertainty is elevated"
                               if n < 5 else None),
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




def _unresolved_acquisition_result(*, home_team_id: int | None, away_team_id: int | None,
                                   kickoff_utc: str, provider: str, reason: str,
                                   route_ledger: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return an honest partial artifact when no eligible evidence can be recovered."""
    return {
        "contract": "58321", "amendment": "AMD290",
        "status": "PARTIAL_EVIDENCE_UNRESOLVED",
        "fixture": {"home_team_id": home_team_id, "away_team_id": away_team_id,
                    "kickoff_utc": kickoff_utc},
        "provider": provider,
        "amd290_connection_resilience": {
            "status": "NO_ELIGIBLE_EVIDENCE",
            "route_ledger": list(route_ledger or []),
            "reason": reason,
            "policy": "Continue audit/reporting; do not fabricate inputs, rates, probabilities, or picks.",
        },
        "native_execution": {"status": "NOT_EXECUTED_MISSING_VERIFIED_INPUTS"},
        "monte_carlo": {"status": "NOT_EXECUTED_MISSING_VERIFIED_INPUTS"},
        "forecast_classes": {"authorization": "BLOCKED_NO_VERIFIED_EVIDENCE"},
        "contract_release_gate": {
            "status": "BLOCKED",
            "blocking_reasons": ["No eligible, provenance-validated match evidence is available for both independent runs."],
        },
        "not_observed": {"missing_evidence": "UNKNOWN", "probabilities": "NOT_COMPUTED"},
        "warning": "Partial diagnostic artifact only; no forecast has been fabricated.",
    }


def _fetch_football_data_independently(run_id: str, team_id: int, kickoff_utc: str,
                                       token: str | None, ledger: list[dict[str, Any]],
                                       attempts: int = 3) -> dict[str, Any] | None:
    """Retry each run/team acquisition independently; preserve errors and no cross-run reuse."""
    acquisition_id = uuid.uuid4().hex
    for attempt in range(1, attempts + 1):
        try:
            value = fetch_team_matches(team_id, kickoff_utc, token=token)
            ledger.append({"run_id": run_id, "team_id": team_id, "attempt": attempt,
                           "route": "football-data.org_team_matches", "status": "SUCCEEDED",
                           "acquisition_id": acquisition_id, "source": value.get("source")})
            return value
        except Exception as exc:
            ledger.append({"run_id": run_id, "team_id": team_id, "attempt": attempt,
                           "route": "football-data.org_team_matches", "status": "FAILED",
                           "acquisition_id": acquisition_id,
                           "error_type": type(exc).__name__, "reason": str(exc)[:300]})
            if attempt < attempts:
                # Honor provider Retry-After when supplied; otherwise use bounded backoff.
                delay = getattr(exc, "retry_after_seconds", None)
                if not isinstance(delay, (int, float)) or delay <= 0:
                    delay = min(2 ** attempt, 8)
                time.sleep(min(max(float(delay), 1.0), 60.0))
    return None

def _eligible_snapshot(snapshot: dict[str, Any], cutoff_epoch: float) -> bool:
    """Only accept provenance-bearing, timezone-aware captures completed by T-10."""
    try:
        stamp = datetime.fromisoformat(snapshot["retrieved_at_utc"].replace("Z", "+00:00"))
        return stamp.tzinfo is not None and stamp.timestamp() <= cutoff_epoch and isinstance(snapshot.get("matches"), list)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _acquire_independent_openligadb_snapshot(
    *, run_id: str, team_id: int, league_shortcut: str, season: int,
    cutoff_epoch: float, fallback_snapshot: dict[str, Any] | None,
    route_ledger: list[dict[str, Any]],
    prefer_cached_only: bool = False,
) -> dict[str, Any] | None:
    """Attempt a fresh source request per run/team; isolate failure and revalidate cache."""
    acquisition_id = uuid.uuid4().hex
    if prefer_cached_only:
        if fallback_snapshot is None or not _eligible_snapshot(fallback_snapshot, cutoff_epoch):
            raise ProviderError(f"{run_id} caller-supplied snapshot is absent or fails T-10 eligibility")
        route_ledger.append({"run_id": run_id, "team_id": team_id,
            "route": "caller_supplied_snapshot_revalidation",
            "status": "VERIFIED_INPUT_NOT_INDEPENDENT_LIVE_CAPTURE",
            "acquisition_id": acquisition_id,
            "retrieved_at_utc": fallback_snapshot["retrieved_at_utc"]})
        return dict(fallback_snapshot)
    try:
        candidate = dict(fetch_league_matches(league_shortcut, season))
        candidate.setdefault("season", season)
        if not _eligible_snapshot(candidate, cutoff_epoch):
            raise ProviderError("fresh capture is invalid, timezone-naive, or later than T-10")
        route_ledger.append({"run_id": run_id, "team_id": team_id,
            "route": "OpenLigaDB_fresh_independent_request", "status": "SUCCEEDED",
            "acquisition_id": acquisition_id,
            "retrieved_at_utc": candidate["retrieved_at_utc"]})
        return candidate
    except Exception as exc:
        route_ledger.append({"run_id": run_id, "team_id": team_id,
            "route": "OpenLigaDB_fresh_independent_request", "status": "FAILED",
            "acquisition_id": acquisition_id,
            "error_type": type(exc).__name__, "reason": str(exc)[:300]})
    if fallback_snapshot is not None and _eligible_snapshot(fallback_snapshot, cutoff_epoch):
        # Shared immutable source data is permitted only as an explicitly degraded,
        # independently revalidated fallback. It is never labelled a fresh capture.
        route_ledger.append({"run_id": run_id, "team_id": team_id,
            "route": "previously_acquired_snapshot_revalidation",
            "status": "VERIFIED_CACHED_REUSE_NOT_INDEPENDENT_LIVE_CAPTURE",
            "retrieved_at_utc": fallback_snapshot["retrieved_at_utc"]})
        return dict(fallback_snapshot)
    route_ledger.append({"run_id": run_id, "team_id": team_id,
        "route": "all_run_local_acquisition_routes_exhausted",
        "status": "UNRESOLVED_NO_ELIGIBLE_EVIDENCE"})
    return None

def _amd370_independence_audit(provider: str, ledger: list[dict[str, Any]],
                                home_team_id: int, away_team_id: int) -> dict[str, Any]:
    """Require four successful, distinct run/team acquisition chains; cache reuse is never independence."""
    expected = {
        ("RUN1", int(home_team_id)), ("RUN1", int(away_team_id)),
        ("RUN2L", int(home_team_id)), ("RUN2L", int(away_team_id)),
    }
    route = ("OpenLigaDB_fresh_independent_request" if provider == "openligadb"
             else "football-data.org_team_matches")
    candidates = [x for x in ledger if x.get("route") == route and x.get("status") == "SUCCEEDED"]
    keys = [(x.get("run_id"), x.get("team_id")) for x in candidates]
    acquisition_ids = [x.get("acquisition_id") for x in candidates]
    passed = (len(candidates) == 4 and set(keys) == expected and len(set(keys)) == 4
              and all(isinstance(x, str) and x for x in acquisition_ids)
              and len(set(acquisition_ids)) == 4)
    return {
        "status": "FOUR_INDEPENDENT_ACQUISITIONS_VERIFIED" if passed else "BLOCKED_INDEPENDENCE_NOT_PROVEN",
        "successful_run_team_pairs": sorted([list(x) for x in keys]),
        "distinct_acquisition_ids": len(set(acquisition_ids)),
        "required_distinct_acquisition_ids": 4,
        "shared_snapshot_or_cache_reuse_allowed_for_release": False,
    }


def _amd370_five_match_window_audit(h1: list, a1: list, h2: list, a2: list) -> dict[str, Any]:
    counts = {
        "run1_home_all_venue": len(h1), "run1_away_all_venue": len(a1),
        "run2l_home_home": len(h2), "run2l_away_away": len(a2),
    }
    passed = all(count >= 5 for count in counts.values())
    return {"status": "FOUR_WINDOWS_AT_LEAST_FIVE" if passed else "BLOCKED_INSUFFICIENT_WINDOW",
            "minimum_per_window": 5, "actual_counts": counts,
            "padding": False, "cross_run_reuse": False}


def run_pipeline(home_team_id: int, away_team_id: int, kickoff_utc: str,
                 token: str | None = None, mc_samples: int = 1_000_000,
                 provider: str = "football-data", league_shortcut: str | None = None,
                 season: int | None = None,
                 snapshot_override: dict[str, Any] | None = None,
                 historical_bundle_override: dict[str, Any] | None = None,
                 allow_partial_non_t10: bool = True,
                 historical_training_fetch: bool = False) -> dict[str, Any]:
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None:
        raise ValueError("kickoff_utc must be timezone-aware")
    kickoff = kickoff.astimezone(timezone.utc)
    cutoff = kickoff.timestamp() - 600
    historical_fallback_attempted = historical_bundle_override is not None
    training_bundle = None
    training_snapshots = []
    amd290_route_ledger: list[dict[str, Any]] = []
    if provider == "openligadb":
        if not league_shortcut or season is None:
            raise ValueError("OpenLigaDB requires --league-shortcut and --season")
        if historical_bundle_override is not None:
            historical_bundle = historical_bundle_override
            historical_snapshots = [dict(x) for x in historical_bundle.get("snapshots", [])]
            if snapshot_override is not None:
                current_found = False
                replaced = []
                for item in historical_snapshots:
                    if int(item.get("season", season)) == season:
                        current = dict(snapshot_override)
                        current.setdefault("season", season)
                        replaced.append(current)
                        current_found = True
                    else:
                        replaced.append(item)
                if not current_found:
                    current = dict(snapshot_override)
                    current.setdefault("season", season)
                    replaced.append(current)
                historical_snapshots = replaced
            snapshot = next((x for x in historical_snapshots if int(x.get("season", season)) == season), None)
        elif snapshot_override is not None:
            snapshot = dict(snapshot_override)
            snapshot.setdefault("season", season)
            historical_snapshots = [snapshot]
            historical_bundle = {
                "status": "OVERRIDE_SINGLE_SNAPSHOT",
                "seasons_acquired": [season],
                "failures": [],
                "deferred_historical_fallback": True,
            }
        else:
            # First attempt: direct current-season acquisition. If it fails, do
            # not globally stop: exhaust the historical/cache acquisition route.
            try:
                snapshot = dict(fetch_league_matches(league_shortcut, season))
                snapshot.setdefault("season", season)
                historical_snapshots = [snapshot]
                historical_bundle = {
                    "provider": "OpenLigaDB", "status": "DIRECT_CURRENT_SEASON_ONLY",
                    "snapshots": historical_snapshots, "failures": [],
                    "seasons_requested": [season], "seasons_acquired": [season],
                    "deferred_historical_fallback": True,
                }
            except Exception as primary_error:
                historical_fallback_attempted = True
                try:
                    historical_bundle = fetch_historical_league_seasons(
                        league_shortcut, season, seasons_back=6, current_snapshot=None)
                except Exception as history_error:
                    historical_bundle = {"status": "HISTORICAL_ROUTE_FAILED",
                                          "snapshots": [], "failures": [{
                                              "type": type(history_error).__name__,
                                              "reason": str(history_error)[:300]}],
                                          "seasons_acquired": []}
                eligible_fallbacks = [x for x in historical_bundle.get("snapshots", [])
                                      if _eligible_snapshot(x, cutoff)]
                historical_snapshots = eligible_fallbacks
                historical_bundle["snapshots"] = eligible_fallbacks
                historical_bundle["status"] = ("FALLBACK_HISTORICAL_SNAPSHOTS_AFTER_DIRECT_FAILURE"
                                               if eligible_fallbacks else "DIRECT_AND_HISTORICAL_UNAVAILABLE")
                historical_bundle["deferred_historical_fallback"] = True
                historical_bundle["primary_failure"] = {
                    "type": type(primary_error).__name__, "reason": str(primary_error)[:300]}
                snapshot = next((x for x in eligible_fallbacks
                                 if int(x.get("season", -1)) == int(season)),
                                eligible_fallbacks[-1] if eligible_fallbacks else None)
        if snapshot is not None:
            retrieved_values = [datetime.fromisoformat(x["retrieved_at_utc"].replace("Z", "+00:00"))
                                for x in historical_snapshots]
            if any(x.tzinfo is None for x in retrieved_values):
                raise ProviderError("OpenLigaDB retrieval timestamp is not timezone-aware")
            retrieved = max(retrieved_values).astimezone(timezone.utc) if retrieved_values else None
        else:
            retrieved = None
        # OpenLigaDB's own adapter contract says retrieved_at_utc is the
        # completed HTTP-response time, NOT a stadium-local immutable T-10
        # snapshot. Even a coincidental timestamp exactly at kickoff-10m is
        # insufficient: it does not attest the stadium timezone, raw snapshot
        # identity, or immutable payload. Never promote it to T-10.
        t10_delta_seconds = abs(retrieved.timestamp() - cutoff) if retrieved is not None else None
        if retrieved is not None and retrieved.timestamp() > cutoff:
            # A new historical HTTP fetch after T-10 cannot become pre-cutoff
            # evidence. Reject this capture immediately; only an already stored
            # immutable pre-cutoff snapshot could be used as cache fallback.
            raise ProviderError(
                "OpenLigaDB response completed after the T-10 eligibility cutoff; "
                "post-cutoff evidence is ineligible even for a partial forecast"
            )
        if retrieved is not None and not allow_partial_non_t10:
            raise ProviderError(
                f"OpenLigaDB strict capture window cannot prove an exact stadium-local T-10 snapshot "
                f"(response timestamp delta={t10_delta_seconds:.3f}s); strict T-10 mode is unavailable"
            )
        t10_capture_status = "NOT_CAPTURED_PARTIAL_PRE_T10"
        # Four independently attempted captures: Run1 home/away and Run2-L
        # home-home/away-away. Each failure is isolated and can use only a
        # previously acquired snapshot that independently passes T-10 validation.
        r1h_snapshot = _acquire_independent_openligadb_snapshot(
            run_id="RUN1", team_id=home_team_id, league_shortcut=league_shortcut,
            season=season, cutoff_epoch=cutoff, fallback_snapshot=snapshot,
            route_ledger=amd290_route_ledger,
            prefer_cached_only=snapshot_override is not None)
        r1a_snapshot = _acquire_independent_openligadb_snapshot(
            run_id="RUN1", team_id=away_team_id, league_shortcut=league_shortcut,
            season=season, cutoff_epoch=cutoff, fallback_snapshot=snapshot,
            route_ledger=amd290_route_ledger,
            prefer_cached_only=snapshot_override is not None)
        r2h_snapshot = _acquire_independent_openligadb_snapshot(
            run_id="RUN2L", team_id=home_team_id, league_shortcut=league_shortcut,
            season=season, cutoff_epoch=cutoff, fallback_snapshot=snapshot,
            route_ledger=amd290_route_ledger,
            prefer_cached_only=snapshot_override is not None)
        r2a_snapshot = _acquire_independent_openligadb_snapshot(
            run_id="RUN2L", team_id=away_team_id, league_shortcut=league_shortcut,
            season=season, cutoff_epoch=cutoff, fallback_snapshot=snapshot,
            route_ledger=amd290_route_ledger,
            prefer_cached_only=snapshot_override is not None)
        def _empty_form(team_id: int) -> dict[str, Any]:
            return {"team_id": team_id, "all_recent": [], "home_recent": [],
                    "away_recent": [], "source": {"provider": "UNKNOWN",
                    "status": "NO_ELIGIBLE_ACQUISITION"}}
        home = team_form(r1h_snapshot, home_team_id, kickoff.isoformat()) if r1h_snapshot else _empty_form(home_team_id)
        away = team_form(r1a_snapshot, away_team_id, kickoff.isoformat()) if r1a_snapshot else _empty_form(away_team_id)
        home_run2l = team_form(r2h_snapshot, home_team_id, kickoff.isoformat()) if r2h_snapshot else _empty_form(home_team_id)
        away_run2l = team_form(r2a_snapshot, away_team_id, kickoff.isoformat()) if r2a_snapshot else _empty_form(away_team_id)
        independent_snapshots = [r1h_snapshot, r1a_snapshot, r2h_snapshot, r2a_snapshot]
        for item in independent_snapshots:
            if item is not None and item.get("source_url") and item.get("retrieved_at_utc"):
                historical_snapshots.append(item)
        # Report the latest actual capture across the four independent requests.
        captured_times = [
            datetime.fromisoformat(x["retrieved_at_utc"].replace("Z", "+00:00"))
            for x in independent_snapshots
            if x is not None and x.get("retrieved_at_utc")
        ]
        retrieved = max(captured_times).astimezone(timezone.utc) if captured_times else retrieved
        # Keep a deduplicated source ledger without merging run payloads.
        source_rows = [{"provider": x.get("provider", "OpenLigaDB"), "source_url": x["source_url"],
                        "retrieved_at_utc": x["retrieved_at_utc"], "season": x.get("season")}
                       for x in historical_snapshots
                       if x is not None and x.get("source_url") and x.get("retrieved_at_utc")]
    elif provider == "football-data":
        # Each run gets separate bounded retries; a failed request never cancels
        # the other three acquisitions and no Run1 response is reused for Run2-L.
        home = _fetch_football_data_independently("RUN1", home_team_id, kickoff.isoformat(), token, amd290_route_ledger)
        away = _fetch_football_data_independently("RUN1", away_team_id, kickoff.isoformat(), token, amd290_route_ledger)
        home_run2l = _fetch_football_data_independently("RUN2L", home_team_id, kickoff.isoformat(), token, amd290_route_ledger)
        away_run2l = _fetch_football_data_independently("RUN2L", away_team_id, kickoff.isoformat(), token, amd290_route_ledger)
        if any(x is None for x in (home, away, home_run2l, away_run2l)):
            return _unresolved_acquisition_result(
                home_team_id=home_team_id, away_team_id=away_team_id,
                kickoff_utc=kickoff.isoformat(), provider=provider,
                reason="one or more independent football-data acquisition routes exhausted retries; missing windows remain UNKNOWN",
                route_ledger=amd290_route_ledger)
        source_rows = [home["source"], away["source"], home_run2l["source"], away_run2l["source"]]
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
    independence_audit = _amd370_independence_audit(
        provider, amd290_route_ledger, home_team_id, away_team_id)
    if independence_audit["status"] != "FOUR_INDEPENDENT_ACQUISITIONS_VERIFIED":
        blocked = _unresolved_acquisition_result(
            home_team_id=home_team_id, away_team_id=away_team_id,
            kickoff_utc=kickoff.isoformat(), provider=provider,
            reason="AMD370 blocked execution: four distinct successful Run1/Run2-L team acquisitions were not proven; shared snapshot/cache fallback cannot qualify.",
            route_ledger=amd290_route_ledger)
        blocked["amd370_independence_audit"] = independence_audit
        return blocked
    # Normal provider acquisition has completed. Only now invoke AMD277's
    # last-resort reconstruction when the directly acquired current windows
    # cannot meet the five-match evidence target.
    # Contract 58321 Run1 consumes exactly the five most recent eligible
    # all-venue matches per team; Run2-L independently consumes five venue-only
    # matches. Additional older rows remain available for audits, not this window.
    h1, a1 = home["all_recent"][:5], away["all_recent"][:5]
    h2, a2 = home_run2l["home_recent"][:5], away_run2l["away_recent"][:5]
    amd277_reconstruction = {
        "status": "NOT_REQUIRED_DIRECT_WINDOWS_SUFFICIENT",
        "direct_window_counts": {"run1_home": len(h1), "run1_away": len(a1),
                                 "run2l_home_home": len(h2), "run2l_away_away": len(a2)},
    }
    if min(len(h1), len(a1), len(h2), len(a2)) < 5:
        if provider == "openligadb":
            # AMD277 is the final recovery stage: only after the current-season
            # direct windows have failed the sample target do we request older
            # seasons. Reuse the already-fetched current snapshot to avoid a
            # duplicate provider request.
            if (historical_bundle_override is None
                    and historical_bundle.get("deferred_historical_fallback")):
                current_snapshot = snapshot
                historical_fallback_attempted = True
                try:
                    historical_bundle = fetch_historical_league_seasons(
                        league_shortcut, season, seasons_back=6,
                        current_snapshot=current_snapshot)
                except Exception as history_error:
                    historical_bundle = {"status": "HISTORICAL_ROUTE_FAILED",
                                          "snapshots": [], "failures": [{
                                              "type": type(history_error).__name__,
                                              "reason": str(history_error)[:300]}],
                                          "seasons_acquired": []}
                # A fallback response retrieved after the eligibility cutoff is
                # excluded. It must not leak post-cutoff evidence into a forecast.
                eligible_snapshots = []
                for item in historical_bundle.get("snapshots", []):
                    stamp = datetime.fromisoformat(
                        item["retrieved_at_utc"].replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        continue
                    if stamp.astimezone(timezone.utc).timestamp() <= cutoff:
                        eligible_snapshots.append(item)
                historical_snapshots = eligible_snapshots
                historical_bundle["snapshots"] = historical_snapshots
                historical_bundle["seasons_acquired"] = [
                    x.get("season") for x in historical_snapshots]
                historical_bundle["late_or_invalid_capture_excluded"] = True
                if current_snapshot is not None and not any(
                        int(x.get("season", -1)) == int(season)
                        for x in historical_snapshots):
                    historical_snapshots.append(current_snapshot)
                    historical_bundle["snapshots"] = historical_snapshots
                    historical_bundle["seasons_acquired"] = [
                        x.get("season") for x in historical_snapshots]
                source_rows = [{
                    "provider": x.get("provider", "OpenLigaDB"),
                    "source_url": x["source_url"],
                    "retrieved_at_utc": x["retrieved_at_utc"],
                    "season": x.get("season"),
                } for x in historical_snapshots]
                eligible_times = [
                    datetime.fromisoformat(x["retrieved_at_utc"].replace("Z", "+00:00"))
                    for x in historical_snapshots
                ]
                if eligible_times:
                    retrieved = max(eligible_times).astimezone(timezone.utc)
            amd277_reconstruction = reconstruct_from_historical_snapshots(
                historical_snapshots, home_team_id=home_team_id,
                away_team_id=away_team_id, kickoff_utc=kickoff.isoformat())
            if amd277_reconstruction.get("status") == "EXECUTED_HISTORICAL_RECONSTRUCTION":
                rebuilt = amd277_reconstruction
                # Independent copies/windows: Run1 all-venue and Run2-L venue-only.
                h1 = rebuilt["run1"]["home"][:5] or h1
                a1 = rebuilt["run1"]["away"][:5] or a1
                h2 = rebuilt["run2l"]["home_home"][:5] or h2
                a2 = rebuilt["run2l"]["away_away"][:5] or a2
        else:
            amd277_reconstruction = {
                "status": "NOT_AVAILABLE_FOR_SELECTED_PROVIDER",
                "reason": "selected provider adapter returned no multi-season raw match bundle",
                "direct_window_counts": {"run1_home": len(h1), "run1_away": len(a1),
                                         "run2l_home_home": len(h2), "run2l_away_away": len(a2)},
            }

    # A single shared multi-season reconstruction bundle may help diagnostics,
    # but it cannot prove a separately reacquired Run2-L evidence window. Keep
    # those rows visible in the audit and fail closed before rate estimation.
    if amd277_reconstruction.get("status") == "EXECUTED_HISTORICAL_RECONSTRUCTION":
        blocked = _unresolved_acquisition_result(
            home_team_id=home_team_id, away_team_id=away_team_id,
            kickoff_utc=kickoff.isoformat(), provider=provider,
            reason=("AMD370 blocked forecast computation: one shared historical reconstruction bundle "
                    "was used to complete windows; a separate Run2-L acquisition of its own five-match "
                    "venue-specific sample has not been proven."),
            route_ledger=amd290_route_ledger)
        blocked["amd277_historical_reconstruction"] = amd277_reconstruction
        blocked["amd370_independence_audit"] = {
            **independence_audit,
            "status": "BLOCKED_SHARED_HISTORICAL_RECONSTRUCTION",
            "historical_reconstruction_is_independent_run2l_acquisition": False,
        }
        return blocked

    if retrieved is None and provider == "openligadb" and historical_snapshots:
        eligible_retrievals = []
        for item in historical_snapshots:
            try:
                stamp = datetime.fromisoformat(item["retrieved_at_utc"].replace("Z", "+00:00"))
                if stamp.tzinfo is not None and stamp.astimezone(timezone.utc).timestamp() <= cutoff:
                    eligible_retrievals.append(stamp.astimezone(timezone.utc))
            except (KeyError, TypeError, ValueError):
                continue
        if eligible_retrievals:
            retrieved = max(eligible_retrievals)

    window_audit = _amd370_five_match_window_audit(h1, a1, h2, a2)
    if window_audit["status"] != "FOUR_WINDOWS_AT_LEAST_FIVE":
        blocked = _unresolved_acquisition_result(
            home_team_id=home_team_id, away_team_id=away_team_id,
            kickoff_utc=kickoff.isoformat(), provider=provider,
            reason=("AMD370 blocked all rate/probability computation: each independent window "
                    f"requires at least five verified matches; actual={window_audit['actual_counts']}"),
            route_ledger=amd290_route_ledger)
        blocked["amd370_sample_window_audit"] = window_audit
        blocked["amd370_independence_audit"] = independence_audit
        return blocked

    # Historical coefficient training is a separate calibration task, not
    # fixture-window reconstruction. It runs only after direct fixture windows
    # have been acquired; it never replaces or expands the frozen five-match
    # Run1/Run2-L samples. The reconstruction fallback above remains last-resort.
    if provider == "openligadb":
        training_bundle = historical_bundle
        training_snapshots = list(historical_snapshots)
        if historical_training_fetch and not historical_fallback_attempted:
            current_snapshot = snapshot
            training_bundle = fetch_historical_league_seasons(
                league_shortcut, season, seasons_back=6,
                current_snapshot=current_snapshot)
            eligible_training_snapshots = []
            for item in training_bundle.get("snapshots", []):
                stamp = datetime.fromisoformat(item["retrieved_at_utc"].replace("Z", "+00:00"))
                if stamp.tzinfo is not None and stamp.astimezone(timezone.utc).timestamp() <= cutoff:
                    eligible_training_snapshots.append(item)
            training_snapshots = eligible_training_snapshots
            training_bundle["snapshots"] = training_snapshots
            training_bundle["seasons_acquired"] = [x.get("season") for x in training_snapshots]
            training_bundle["late_or_invalid_capture_excluded"] = True

    # Small verified samples remain usable with explicit low-sample uncertainty.
    # No records are padded, and a truly empty team window remains UNKNOWN/error.
    r1_home = _expected_goals(h1, a1)
    r1_away = _expected_goals(a1, h1)
    r2_home = _expected_goals(h2, a2)
    r2_away = _expected_goals(a2, h2)

    # AMD269: derive league/team DNA separately for each run. No forecast effect
    # is allowed unless a frozen chronological coefficient registry is supplied.
    league_matches = snapshot.get("matches", []) if provider == "openligadb" and snapshot is not None else []
    dna_package = build_dna_package(
        kickoff_utc=kickoff.isoformat(),
        run1_home=h1, run1_away=a1,
        run2l_home_home=h2, run2l_away_away=a2,
        league_matches=league_matches,
    )
    amd271_training = {"status": "NOT_EXECUTED_PROVIDER_HAS_NO_LEAGUE_HISTORY",
                       "run1": {"status": "BLOCKED_NO_TRAINING_ROWS", "registry": []},
                       "run2l": {"status": "BLOCKED_NO_TRAINING_ROWS", "registry": []}}
    if provider == "openligadb":
        try:
            canonical = []
            for historical in training_snapshots:
                canonical.extend(normalize_openligadb_matches(
                    historical, source_url=historical["source_url"],
                    retrieved_at_utc=historical["retrieved_at_utc"],
                    dependency_group=f"openligadb:{league_shortcut}:{historical.get('season', season)}"))
            canonical = [x for x in canonical if datetime.fromisoformat(x["kickoff_utc"].replace("Z","+00:00")) < kickoff]
            training_rows = build_training_rows(canonical)
            amd271_training = train_both(training_rows, kickoff_utc=kickoff.isoformat())
            amd271_training["source_audit"] = {
                "provider": "OpenLigaDB", "seasons_acquired": (training_bundle or {}).get("seasons_acquired", []),
                "seasons_failed": (training_bundle or {}).get("failures", []),
                "canonical_match_count": len(canonical),
                "data_fingerprint": __import__("hashlib").sha256(
                    json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                "independent_provider_count": 1,
                "provider_dependency_group": "OpenLigaDB",
            }
        except (TrainingError, KeyError, TypeError, ValueError) as exc:
            amd271_training = {"status": "BLOCKED_HISTORICAL_TRAINING_INPUT_INVALID",
                               "reason": str(exc),
                               "run1": {"status": "BLOCKED", "registry": []},
                               "run2l": {"status": "BLOCKED", "registry": []}}
    r1_registry = amd271_training.get("run1", {}).get("registry", [])
    r2_registry = amd271_training.get("run2l", {}).get("registry", [])
    dna_run1 = apply_dna_coefficients(
        dna_package, "RUN1", r1_home["lambda"], r1_away["lambda"],
        registry=r1_registry, kickoff_utc=kickoff.isoformat())
    dna_run2l = apply_dna_coefficients(
        dna_package, "RUN2L", r2_home["lambda"], r2_away["lambda"],
        registry=r2_registry, kickoff_utc=kickoff.isoformat())
    # Effects are applied only when the independent chronological holdout gates pass.
    cfg1 = RunConfig(dna_run1["adjusted_lambda"]["HOME"], dna_run1["adjusted_lambda"]["AWAY"], seed=58321,
                     samples=mc_samples, kickoff_utc=kickoff.isoformat())
    cfg2 = RunConfig(dna_run2l["adjusted_lambda"]["HOME"], dna_run2l["adjusted_lambda"]["AWAY"], seed=58322,
                     samples=mc_samples, kickoff_utc=kickoff.isoformat())
    pair = execute_pair(cfg1, cfg2)
    # AMD302 mainline-safe port: apply the inclusive 2pp draw selector to the
    # independently generated full-space vectors before freezing Run1 and
    # applying Run1 Hard-Zero to Run2-L. No probability vector is blended.
    from contract58321_selection_policy import select_primary, select_survivor
    def _amd302_vector(run_output: dict[str, Any]) -> dict[str, float]:
        distribution = run_output.get("distribution", {})
        if not isinstance(distribution, dict):
            raise ValueError("AMD302 requires a complete native 1/X/2 distribution")
        vector = {"1": float(distribution["p1"]),
                  "X": float(distribution["px"]),
                  "2": float(distribution["p2"])}
        total = sum(vector.values())
        if any(not math.isfinite(v) or v < 0 for v in vector.values()) or abs(total - 1.0) > 1e-6:
            raise ValueError("AMD302 rejected an invalid native probability vector")
        return vector
    _amd302_run1_selection = select_primary(_amd302_vector(pair["run1"]))
    pair["run1"]["selected"] = _amd302_run1_selection["selected"]
    pair["run1"]["selection_policy_audit"] = _amd302_run1_selection
    _amd302_run2l_selection = select_survivor(
        _amd302_vector(pair["run2l"]), _amd302_run1_selection["selected"])
    pair["run2l"]["hard_zero"]["selected"] = _amd302_run2l_selection["selected"]
    pair["run2l"]["hard_zero"]["conditional"] = _amd302_run2l_selection["conditional"]
    pair["run2l"]["hard_zero"]["selection_policy_audit"] = _amd302_run2l_selection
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
    # AMD334: audit independent strength/context before team-win authorization.
    # This gate is audit-only and never mutates goal rates or probabilities.
    amd334_strength_context = reconcile_strength_context(
        run1_home=h1, run1_away=a1,
        run2l_home=h2, run2l_away=a2,
        run1_selected=frozen_run1_class,
        run2l_selected=run2l_selected_class,
    )
    double_chance_union = list(dict.fromkeys([frozen_run1_class, run2l_selected_class]))

    # AMD292: a high draw mass must not be discarded in favour of a team win
    # merely because both teams have attacking capacity. The current results-only
    # provider path has no complete event-state/late-intent observations, so this
    # gate deliberately blocks team-win secondary release rather than inventing
    # draw acceptance or late winning intent. Each run is audited independently.
    def _amd292_late_draw_audit(run_key: str) -> dict[str, Any]:
        run_output = pair.get(run_key, {})
        distribution = run_output.get("distribution", {}) if isinstance(run_output, dict) else {}
        draw_probability = distribution.get("px") if isinstance(distribution, dict) else None
        if draw_probability is None:
            return {
                "status": "BLOCKED_DRAW_PROBABILITY_UNAVAILABLE",
                "release_team_win_as_secondary": False,
                "draw_probability": None,
                "calibrated_probability_claim": False,
            }
        return late_draw_behavior_audit({"draw_probability": draw_probability, "teams": {}})

    run1_draw_probability = (
        pair.get("run1", {}).get("distribution", {}).get("px")
        if isinstance(pair.get("run1"), dict) and isinstance(pair.get("run1", {}).get("distribution"), dict)
        else None
    )
    run2l_draw_probability = (
        pair.get("run2l", {}).get("distribution", {}).get("px")
        if isinstance(pair.get("run2l"), dict) and isinstance(pair.get("run2l", {}).get("distribution"), dict)
        else None
    )
    amd292_late_draw_behavior = {
        "Run1": _amd292_late_draw_audit("run1"),
        "Run2-L": _amd292_late_draw_audit("run2l"),
        "runs_independent": True,
        "probabilities_averaged": False,
        "team_win_secondary_release_allowed": False,
        "status": "BLOCKED_MISSING_VERIFIED_LATE_DRAW_AND_LEAD_CONTROL_EVIDENCE",
        "policy": "No team-win secondary is authorized from attacking strength alone; require both teams' independently sourced late-state behavior for each run.",
        "required_features": [
            "draw_acceptance", "late_win_intent",
            "late_goal_creation_hazard", "late_goal_concession_hazard",
            "lead_possession_retention", "lead_territory_control",
            "lead_tempo_control", "lead_opponent_chance_suppression",
            "score_state_transitions", "substitution_effects",
        ],
        "run1_draw_probability": run1_draw_probability,
        "run2l_draw_probability": run2l_draw_probability,
        "consumer": "AMD292 late_draw_behavior_audit; final secondary-selection release guard",
    }

    return {
        "contract": "58321",
        "amendment": "AMD257",
        "status": "EXECUTED_PARTIAL_RESULTS_ONLY",
        "retrieved_at_utc": retrieved.isoformat(),
        "t10_cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),
        "fixture": {"home_team_id": home_team_id, "away_team_id": away_team_id,
                    "kickoff_utc": kickoff.isoformat()},
        "sources": source_rows,
        "samples": {"run1_home_recent": h1, "run1_away_recent": a1,
                    "run2l_home_home": h2, "run2l_away_away": a2},
        "amd277_historical_reconstruction": amd277_reconstruction,
        "amd370_independence_audit": independence_audit,
        "amd370_sample_window_audit": window_audit,
        "amd290_connection_resilience": {
            "status": ("ALL_FOUR_LIVE_ACQUISITIONS_SUCCEEDED"
                       if len(amd290_route_ledger) == 4
                       and all(x.get("status") == "SUCCEEDED" for x in amd290_route_ledger)
                       else "PARTIAL_USING_REVALIDATED_EVIDENCE_OR_PROVIDER_FALLBACK"),
            "route_ledger": amd290_route_ledger,
            "run1_and_run2l_reacquisition_attempted_separately": True,
            "run2l_never_consumes_run1_derived_parameters": True,
            "shared_snapshot_fallback_is_not_mislabelled_independent_live_capture": True,
            "unresolved_data_policy": "UNKNOWN_NOT_ZERO_NO_SILENT_DEFAULT",
        },
        "sample_quality": {
            "minimum_target_per_window": 5,
            "actual_counts": {"run1_home": len(h1), "run1_away": len(a1),
                              "run2l_home_home": len(h2), "run2l_away_away": len(a2)},
            "below_five_is_not_padded": True,
            "low_sample_uncertainty": "posterior variance and sample count are retained in rate components",
        },
        "estimated_parameters": {
            "run1": {"home_lambda": r1_home, "away_lambda": r1_away},
            "run2l": {"home_lambda": r2_home, "away_lambda": r2_away},
        },
        "amd271_historical_training": amd271_training,
        "amd271_training_acquisition": {
            "status": (training_bundle or {}).get("status", "NOT_AVAILABLE"),
            "seasons_acquired": (training_bundle or {}).get("seasons_acquired", []),
            "seasons_failed": (training_bundle or {}).get("failures", []),
            "cache_audit": (training_bundle or {}).get("cache_audit", {}),
            "purpose": "CALIBRATION_TRAINING_ONLY_NOT_FIXTURE_SAMPLE_RECONSTRUCTION",
        },
        "amd269_dna": {
            "feature_package": dna_package,
            "run1_numeric_mapping": dna_run1,
            "run2l_numeric_mapping": dna_run2l,
            "status": "AMD271_HISTORICAL_TRAINING_ATTEMPTED",
            "historical_training": amd271_training,
            "required_next_step": "Resolve BLOCKED status from source coverage/holdout evidence; never substitute unvalidated coefficients",
        },
        "amd270_draw_state": {
            "status": "NOT_EXECUTED_MISSING_COMPLETE_EVENT_TIMELINES",
            "required_inputs": ["five complete event timelines per team/run", "score-state before/after each goal", "verified match duration", "source/evidence IDs", "team/opponent identity"],
            "required_numeric_features": ["draw_persistence", "equalizer_access", "equalizer_conversion", "lead_protection", "draw_recovery", "late_equalizer_hazard", "score_state_transitions"],
            "forecast_effect_status": "NOT_APPLIED",
            "reason": "AMD257 results-only providers supply final scores, not complete event-state timelines; no stateful parameters are inferred from final scores.",
        },
        "native_execution": pair,
        "forecast_classes": {
            "run1_selected_class": frozen_run1_class,
            "run2l_pre_hard_zero_vector": run2l_pre_hard_zero,
            "run2l_conditional_vector": run2l_conditional,
            "run2l_selected_class": run2l_selected_class,
            "double_chance_union": double_chance_union,
            "selection_basis": "AMD302 inclusive <=2pp draw-vs-either-win rule applied independently to Run1 and Run2-L after frozen Run1 Hard-Zero",
            "amd302_run1_selection_audit": _amd302_run1_selection,
            "amd302_run2l_selection_audit": _amd302_run2l_selection,
            "amd292_late_draw_behavior": amd292_late_draw_behavior,
            "amd334_strength_context": amd334_strength_context,
            "secondary_selection_authorization": "BLOCKED_MISSING_VERIFIED_STRENGTH_CONTEXT_AND_LATE_DRAW_EVIDENCE",
            "authorization": "DIAGNOSTIC_ONLY_NOT_FULL_CONTRACT_EXECUTION",
        },
        "contract_release_gate": {
            "status": "BLOCKED_PARTIAL_BASELINE",
            "blocking_reasons": [
                "AMD257 is a results-only Poisson baseline, not the AMD263 sequential four-engine server-consumption pipeline",
                "player roles/minutes/availability and tactical/event features are not fully reconstructed and consumed",
                "AMD334 strength/context reconciliation is blocked: opponent-quality-adjusted form, validated baseline strength, and validated home advantage are unavailable",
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
            "opponent_quality_adjustment": "UNKNOWN",
            "validated_baseline_or_season_strength": "UNKNOWN",
            "validated_home_advantage_coefficient": "UNKNOWN",
            "exact_stadium_t10_capture": "NOT_CAPTURED",
            "t10_capture_gate": t10_capture_status,
            "provider_scope": "OPENLIGADB_RESULTS_FIXTURES_ONLY" if provider == "openligadb" else "FOOTBALL_DATA_RESULTS_ONLY",
            "four_engine_full_tactical_consensus": "NOT_EXECUTED",
            "empirical_calibration": "NOT_ESTABLISHED",
        },
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
        "warning": "Executable score-based baseline with estimated goal rates; not a calibrated or full tactical prediction.",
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
    # Resolve from the direct current-season source first. If that connection
    # fails, attempt historical/cache acquisition before declaring identity unknown.
    try:
        snapshot = dict(fetch_league_matches(league_shortcut, season))
        snapshot.setdefault("season", season)
        name_resolution_acquisition = {"status": "DIRECT_CURRENT_SEASON", "failures": []}
    except Exception as primary_error:
        try:
            fallback_bundle = fetch_historical_league_seasons(
                league_shortcut, season, seasons_back=6, current_snapshot=None)
        except Exception as history_error:
            return _unresolved_acquisition_result(
                home_team_id=None, away_team_id=None,
                kickoff_utc=str(kickoff_utc or "UNKNOWN"), provider="openligadb",
                reason=("fixture-name direct and historical resolution routes failed; "
                        f"direct={type(primary_error).__name__}: {primary_error}; "
                        f"historical={type(history_error).__name__}: {history_error}"),
                route_ledger=[
                    {"route": "OpenLigaDB_fixture_resolution", "status": "FAILED",
                     "error_type": type(primary_error).__name__, "reason": str(primary_error)[:300]},
                    {"route": "OpenLigaDB_historical_resolution", "status": "FAILED",
                     "error_type": type(history_error).__name__, "reason": str(history_error)[:300]},
                ])
        fallback_rows = list(fallback_bundle.get("snapshots", []))
        if kickoff_utc:
            kickoff_check = datetime.fromisoformat(str(kickoff_utc).replace("Z", "+00:00"))
            if kickoff_check.tzinfo is None:
                raise ValueError("kickoff_utc must be timezone-aware")
            cutoff_check = kickoff_check.timestamp() - 600
            fallback_rows = [x for x in fallback_rows if _eligible_snapshot(x, cutoff_check)]
        if not fallback_rows:
            return _unresolved_acquisition_result(
                home_team_id=None, away_team_id=None,
                kickoff_utc=str(kickoff_utc or "UNKNOWN"), provider="openligadb",
                reason=("fixture-name resolution source failed and no eligible historical "
                        f"snapshot could be recovered; primary={type(primary_error).__name__}: {primary_error}"),
                route_ledger=[{"route": "OpenLigaDB_fixture_resolution", "status": "FAILED",
                               "error_type": type(primary_error).__name__, "reason": str(primary_error)[:300]},
                              {"route": "OpenLigaDB_historical_resolution", "status": "NO_ELIGIBLE_SNAPSHOT",
                               "failures": fallback_bundle.get("failures", [])}])
        # Merge immutable historical rows only for exact team-name resolution;
        # fixture identity is still separately checked below before execution.
        merged_matches = []
        seen = set()
        for item in fallback_rows:
            for match in item.get("matches", []):
                key = str(match.get("match_id"))
                if key not in seen:
                    seen.add(key)
                    merged_matches.append(match)
        snapshot = dict(fallback_rows[-1])
        snapshot["matches"] = merged_matches
        snapshot["source_url"] = "MULTI_SEASON_HISTORICAL_RESOLUTION"
        snapshot["retrieved_at_utc"] = max(x["retrieved_at_utc"] for x in fallback_rows)
        name_resolution_acquisition = {
            "status": "HISTORICAL_FALLBACK_AFTER_DIRECT_FAILURE",
            "primary_failure": f"{type(primary_error).__name__}: {primary_error}",
            "seasons_acquired": fallback_bundle.get("seasons_acquired", []),
            "failures": fallback_bundle.get("failures", []),
        }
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
            raise ProviderError(
                "Supplied kickoff does not uniquely match the exact home/away fixture "
                "in the selected league-season snapshot"
            )
        fixture = matching[0]
    result = run_pipeline(
        resolved["home_team"]["id"], resolved["away_team"]["id"], kickoff_utc,
        mc_samples=mc_samples, provider="openligadb", league_shortcut=league_shortcut,
        season=season, snapshot_override=None,
        historical_training_fetch=True,
        allow_partial_non_t10=allow_partial_non_t10)
    result["fixture"]["home_team_name"] = resolved["home_team"]["name"]
    result["fixture"]["away_team_name"] = resolved["away_team"]["name"]
    if fixture is not None:
        result["fixture"]["match_id"] = fixture.get("match_id")
        result["fixture"]["competition"] = fixture.get("league")
        result["fixture"]["stadium_timezone_id"] = fixture.get("timezone_id")
    result["team_name_resolution"] = resolved
    result["name_resolution_acquisition"] = name_resolution_acquisition
    # AMD386: make the independent goal-sequence cross-check part of every
    # named prediction invocation. Its result remains diagnostic until engines
    # explicitly consume the typed, provenance-bound feature.
    result["amd386_goal_sequence_crosscheck"] = _amd386_named_prediction_goal_crosscheck(
        snapshot, resolved, kickoff_utc)
    # AMD323: collect independent StatsBomb Run1/Run2-L evidence during the
    # normal named-fixture prediction path. This is diagnostic evidence only:
    # AMD305 has no validated four-engine numeric consumer and cannot alter picks.
    competition_name = os.getenv("AMD305_COMPETITION_NAME") or str(
        (fixture or {}).get("league") or league_shortcut)
    season_name = os.getenv("AMD305_SEASON_NAME") or str(season)
    try:
        amd305 = collect_historical_xg_windows(
            home_team_name=resolved["home_team"]["name"],
            away_team_name=resolved["away_team"]["name"],
            kickoff_utc=kickoff_utc,
            competition_name=competition_name,
            season_name=season_name,
            max_matches=int(os.getenv("AMD305_MAX_MATCHES", "10")),
        )
        result["amd305_historical_xg"] = {
            "status": amd305.get("status", "UNKNOWN_COLLECTOR_STATUS"),
            "collector_result": amd305,
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "competition_name_used": competition_name,
            "season_name_used": season_name,
        }
    except Exception as exc:
        # Optional evidence-source failure must not stop the native baseline.
        result["amd305_historical_xg"] = {
            "status": "SOURCE_OR_COLLECTOR_FAILURE",
            "error_type": type(exc).__name__,
            "reason": str(exc)[:300],
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "competition_name_used": competition_name,
            "season_name_used": season_name,
        }
    # AMD324: independently reacquire the keyless Open-Matchday daily CSV
    # aggregate for Run1 and Run2-L. It enriches the audit only; no forecast
    # probability or pick is changed until validated feature consumers exist.
    try:
        open_matchday_competition_name = str((fixture or {}).get("league") or league_shortcut)
        amd324 = collect_open_matchday_independent_runs(
            competition_name=open_matchday_competition_name,
            season_start_year=int(season),
            home_team=resolved["home_team"]["name"],
            away_team=resolved["away_team"]["name"],
            kickoff_utc=kickoff_utc,
        )
        result["amd324_open_matchday"] = {
            "status": amd324.get("status", "UNKNOWN_COLLECTOR_STATUS"),
            "collector_result": amd324,
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        }
    except Exception as exc:
        # Optional source failure cannot stop the native baseline.
        result["amd324_open_matchday"] = {
            "status": "SOURCE_OR_COLLECTOR_FAILURE",
            "error_type": type(exc).__name__,
            "reason": str(exc)[:300],
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        }
    # AMD325: optional independent football-data.org results source.
    # Four requests are reacquired independently; no probabilities are changed.
    try:
        amd325 = collect_football_data_independent_windows(
            home_team_name=resolved["home_team"]["name"],
            away_team_name=resolved["away_team"]["name"],
            league_shortcut=league_shortcut,
            season_start_year=int(season),
            kickoff_utc=kickoff_utc,
            max_attempts=int(os.getenv("AMD325_MAX_ATTEMPTS", "3")),
        )
        result["amd325_football_data"] = {
            "status": amd325.get("status", "UNKNOWN_COLLECTOR_STATUS"),
            "collector_result": amd325,
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        }
    except Exception as exc:
        # A provider exception must not stop the native baseline or other sources.
        result["amd325_football_data"] = {
            "status": "SOURCE_OR_COLLECTOR_FAILURE",
            "error_type": type(exc).__name__,
            "reason": str(exc)[:300],
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        }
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
