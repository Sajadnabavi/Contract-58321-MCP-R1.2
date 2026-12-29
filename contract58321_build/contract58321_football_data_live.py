"""AMD325 optional football-data.org source wired for independent 58321 windows.

This is a results-only, free-tier source. It resolves the named fixture through
football-data's own competition schedule, then makes four independent team
requests: Run1 home/away all-venue and Run2-L home-only/away-only. Every
acquisition must complete before fixture T-10. No xG, lineups, player or
tactical facts are fabricated or consumed.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone, timedelta
from typing import Any

from contract58321_football_data_adapter import (
    BASE, ProviderError, _get as _provider_get, _utc as _provider_utc,
    fetch_team_matches,
)
from contract58321_open_matchday import _norm_team

LEAGUE_CODES = {
    "bl1": "BL1", "bl2": "BL2",
    "pl": "PL", "epl": "PL", "eng1": "PL",
    "pd": "PD", "laliga": "PD",
    "sa": "SA", "seriea": "SA",
    "fl1": "FL1", "ligue1": "FL1",
    "ded": "DED", "eredivisie": "DED",
    "ppl": "PPL", "primeiraliga": "PPL",
}


def _utc(value: str) -> datetime:
    return _provider_utc(value)



def _window_digest(rows: list[dict[str, Any]]) -> str:
    """Fingerprint the selected analytical window, separately from the raw API response.

    football-data returns the same team-history response endpoint for all-venue and
    venue-filtered requests. Comparing only the raw response hash therefore cannot
    prove whether the selected Run1 and Run2-L windows are the same or different.
    """
    fields = ("match_id", "date", "team_id", "opponent_id", "venue", "result",
              "goals_for", "goals_against", "competition_id", "duration")
    canonical = [{key: row.get(key) for key in fields} for row in rows]
    canonical.sort(key=lambda row: (str(row.get("date") or ""), str(row.get("match_id") or "")))
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def _retry_provider_call(call, *, cutoff: datetime, max_attempts: int):
    attempts = 0
    while True:
        attempts += 1
        try:
            value = call()
            return value, {"attempts": attempts, "status": "SUCCESS"}
        except ProviderError as exc:
            retry_after = exc.retry_after_seconds
            if attempts >= max_attempts or retry_after is None or retry_after > 30:
                return None, {
                    "attempts": attempts, "status": "FAILED",
                    "error_type": type(exc).__name__, "reason": str(exc)[:300],
                    "retry_after_seconds": retry_after,
                }
            now = datetime.now(timezone.utc)
            if now + timedelta(seconds=retry_after) >= cutoff:
                return None, {
                    "attempts": attempts, "status": "BLOCKED_RETRY_WOULD_CROSS_T10",
                    "error_type": type(exc).__name__, "reason": str(exc)[:300],
                    "retry_after_seconds": retry_after,
                }
            time.sleep(retry_after)
        except Exception as exc:
            return None, {
                "attempts": attempts, "status": "FAILED",
                "error_type": type(exc).__name__, "reason": str(exc)[:300],
                "retry_after_seconds": None,
            }


def _fixture_identity_matches(match: dict[str, Any], home: str, away: str,
                              kickoff: datetime) -> bool:
    if match.get("status") not in {"SCHEDULED", "TIMED"}:
        return False
    try:
        match_kickoff = _utc(match["utcDate"])
    except (KeyError, TypeError, ValueError):
        return False
    if abs((match_kickoff - kickoff).total_seconds()) > 90:
        return False
    home_obj = match.get("homeTeam") or {}
    away_obj = match.get("awayTeam") or {}
    if not isinstance(home_obj, dict) or not isinstance(away_obj, dict):
        return False
    return (
        _norm_team(str(home_obj.get("name") or "")) == _norm_team(home)
        and _norm_team(str(away_obj.get("name") or "")) == _norm_team(away)
    )


def collect_football_data_independent_windows(
    *,
    home_team_name: str,
    away_team_name: str,
    league_shortcut: str,
    season_start_year: int,
    kickoff_utc: str,
    token: str | None = None,
    max_attempts: int = 3,
) -> dict[str, Any]:
    """Collect four independent results windows; all provider failures are isolated."""
    if not isinstance(home_team_name, str) or not home_team_name.strip():
        raise ValueError("home_team_name must be a non-empty string")
    if not isinstance(away_team_name, str) or not away_team_name.strip():
        raise ValueError("away_team_name must be a non-empty string")
    if _norm_team(home_team_name) == _norm_team(away_team_name):
        raise ValueError("home and away team identities must be distinct")
    if not isinstance(league_shortcut, str) or not league_shortcut.strip():
        raise ValueError("league_shortcut must be a non-empty string")
    if not isinstance(season_start_year, int) or isinstance(season_start_year, bool) or season_start_year < 1900:
        raise ValueError("season_start_year must be a valid integer")
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or not 1 <= max_attempts <= 3:
        raise ValueError("max_attempts must be between 1 and 3")

    token = (token or os.getenv("FOOTBALL_DATA_TOKEN", "")).strip()
    if not token:
        return {
            "status": "NOT_CONFIGURED", "provider": "football-data.org v4",
            "reason": "FOOTBALL_DATA_TOKEN is absent; no request was attempted.",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    kickoff = _utc(kickoff_utc)
    cutoff = kickoff - timedelta(minutes=10)
    now = datetime.now(timezone.utc)
    if now >= cutoff:
        return {
            "status": "BLOCKED_POST_T10", "provider": "football-data.org v4",
            "kickoff_utc": kickoff.isoformat(), "t10_cutoff_utc": cutoff.isoformat(),
            "reason": "Current time is at or after fixture T-10; no post-cutoff acquisition allowed.",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    shortcut = league_shortcut.strip().casefold()
    competition_code = LEAGUE_CODES.get(shortcut)
    if not competition_code:
        return {
            "status": "UNSUPPORTED_COMPETITION_MAPPING",
            "league_shortcut": league_shortcut,
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    fixture_url = f"{BASE}/competitions/{competition_code}/matches?season={season_start_year}"
    fixture_result, fixture_attempt = _retry_provider_call(
        lambda: _provider_get(fixture_url, token), cutoff=cutoff,
        max_attempts=max_attempts,
    )
    if fixture_result is None:
        return {
            "status": "SOURCE_FAILURE", "provider": "football-data.org v4",
            "competition_code": competition_code, "fixture_request": fixture_attempt,
            "source_ledger": [],
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    fixture_payload, fixture_retrieved = fixture_result
    if fixture_retrieved.tzinfo is None or fixture_retrieved.utcoffset() is None:
        return {
            "status": "UNKNOWN_FIXTURE_RETRIEVAL_TIMESTAMP",
            "reason": "Fixture schedule response completion timestamp is not timezone-aware.",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }
    fixture_retrieved = fixture_retrieved.astimezone(timezone.utc)
    if fixture_retrieved > cutoff:
        return {
            "status": "BLOCKED_POST_T10", "provider": "football-data.org v4",
            "fixture_retrieved_at_utc": fixture_retrieved.isoformat(),
            "t10_cutoff_utc": cutoff.isoformat(),
            "reason": "Fixture schedule response completed after T-10.",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    fixture_digest = hashlib.sha256(
        json.dumps(fixture_payload, sort_keys=True, separators=(",", ":"),
                   ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    fixture_source_id = (
        f"football-data-fixtures-{competition_code}-{season_start_year}-"
        f"{fixture_digest[:16]}-{fixture_retrieved.strftime('%Y%m%dT%H%M%S%fZ')}"
    )
    fixture_candidates = [
        match for match in fixture_payload["matches"]
        if isinstance(match, dict)
        and _fixture_identity_matches(match, home_team_name, away_team_name, kickoff)
    ]
    fixture_ledger = {
        "provider": "football-data.org v4",
        "source_id": fixture_source_id,
        "acquisition_id": fixture_source_id,
        "url": fixture_url,
        "retrieved_at_utc": fixture_retrieved.isoformat(),
        "payload_sha256": fixture_digest,
        "response_match_count": len(fixture_payload["matches"]),
        "evidence_class": "REAL_DIRECT_PROVIDER_RESPONSE",
        "provider_independence_status": "DISTINCT_PROVIDER_ENDPOINT_UNDERLYING_FEED_PROVENANCE_NOT_VERIFIED",
        "scope": "fixture identity and team-ID resolution only",
    }
    if len(fixture_candidates) != 1:
        return {
            "status": "FIXTURE_NOT_FOUND" if not fixture_candidates else "FIXTURE_MATCH_AMBIGUOUS",
            "provider": "football-data.org v4",
            "competition_code": competition_code,
            "fixture_candidate_count": len(fixture_candidates),
            "fixture_source": fixture_ledger,
            "source_ledger": [fixture_ledger],
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    fixture = fixture_candidates[0]
    home_id = (fixture.get("homeTeam") or {}).get("id")
    away_id = (fixture.get("awayTeam") or {}).get("id")
    if (not isinstance(home_id, int) or isinstance(home_id, bool) or home_id < 1
            or not isinstance(away_id, int) or isinstance(away_id, bool) or away_id < 1):
        return {
            "status": "FIXTURE_TEAM_ID_UNKNOWN",
            "fixture_source": fixture_ledger, "source_ledger": [fixture_ledger],
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        }

    windows = [
        ("RUN1_HOME_ALL_VENUE", home_id, "all_recent"),
        ("RUN1_AWAY_ALL_VENUE", away_id, "all_recent"),
        ("RUN2L_HOME_HOME_ONLY", home_id, "home_recent"),
        ("RUN2L_AWAY_AWAY_ONLY", away_id, "away_recent"),
    ]
    acquired: dict[str, dict[str, Any]] = {}
    source_ledger = [fixture_ledger]
    for label, team_id, row_key in windows:
        value, attempt = _retry_provider_call(
            lambda team_id=team_id: fetch_team_matches(
                team_id, kickoff.isoformat(), token=token
            ),
            cutoff=cutoff, max_attempts=max_attempts,
        )
        if value is None:
            failure_id = f"{fixture_source_id}:{label}:failed:{attempt['attempts']}"
            acquired[label] = {
                "status": attempt["status"], "rows": [],
                "attempt": attempt, "acquisition_id": failure_id,
            }
            source_ledger.append({
                "provider": "football-data.org v4",
                "source_id": failure_id, "acquisition_id": failure_id,
                "run_window": label, "evidence_class": "SOURCE_FAILURE",
                "provider_independence_status": "DISTINCT_PROVIDER_ENDPOINT_UNDERLYING_FEED_PROVENANCE_NOT_VERIFIED",
                "reason": attempt.get("reason"),
            })
            continue

        rows = [dict(row) for row in (value.get(row_key) or [])[:5]]
        source = dict(value.get("source") or {})
        provider_response_source_id = source.get("source_id")
        window_digest = _window_digest(rows)
        # Request identity is unique per acquisition even when the provider serves
        # identical raw response bytes to multiple analytical windows. The raw
        # response hash and selected-window hash remain separate evidence fields.
        acquisition_id = (
            f"{fixture_source_id}:{label}:{window_digest[:16]}:attempt-{attempt['attempts']}"
        )
        window_scope = {
            "RUN1_HOME_ALL_VENUE": "five newest completed matches, all venues",
            "RUN1_AWAY_ALL_VENUE": "five newest completed matches, all venues",
            "RUN2L_HOME_HOME_ONLY": "five newest completed home matches only",
            "RUN2L_AWAY_AWAY_ONLY": "five newest completed away matches only",
        }[label]
        source.update({
            "provider_response_source_id": provider_response_source_id,
            "acquisition_id": acquisition_id,
            "run_window": label,
            "window_scope": window_scope,
            "window_payload_sha256": window_digest,
            "window_match_ids": [str(row.get("match_id")) for row in rows],
            "attempts": attempt["attempts"],
            "evidence_class": "REAL_DIRECT_PROVIDER_RESPONSE",
            "provider_independence_status": "DISTINCT_REQUEST_AND_WINDOW_AUDIT; UNDERLYING_FEED_PROVENANCE_NOT_VERIFIED",
        })
        for row in rows:
            row["acquisition_id"] = acquisition_id
            row["available_at_utc"] = None
            row["result_publication_time_status"] = (
                "UNKNOWN_PROVIDER_HISTORY_PUBLICATION_TIMESTAMP"
            )
        acquired[label] = {
            "status": "EXECUTED" if len(rows) >= 5 else (
                "PARTIAL_LOW_SAMPLE" if rows else "UNKNOWN_NO_ELIGIBLE_MATCHES"
            ),
            "rows": rows, "source": source, "attempt": attempt,
            "acquisition_id": acquisition_id,
            "window_payload_sha256": window_digest,
            "window_match_ids": [str(row.get("match_id")) for row in rows],
            "rejected_rows": value.get("rejected_rows", {}),
        }
        source_ledger.append(source)

    counts = {
        label: len(acquired[label]["rows"])
        for label, _, _ in windows
    }
    any_rows = any(count > 0 for count in counts.values())
    target_met = all(count >= 5 for count in counts.values())
    run1_home = acquired["RUN1_HOME_ALL_VENUE"]["rows"]
    run1_away = acquired["RUN1_AWAY_ALL_VENUE"]["rows"]
    run2_home = acquired["RUN2L_HOME_HOME_ONLY"]["rows"]
    run2_away = acquired["RUN2L_AWAY_AWAY_ONLY"]["rows"]
    run1_ids = {row.get("match_id") for row in run1_home + run1_away}
    run2_ids = {row.get("match_id") for row in run2_home + run2_away}
    run1_home_source = acquired["RUN1_HOME_ALL_VENUE"].get("source", {})
    run2_home_source = acquired["RUN2L_HOME_HOME_ONLY"].get("source", {})
    run1_away_source = acquired["RUN1_AWAY_ALL_VENUE"].get("source", {})
    run2_away_source = acquired["RUN2L_AWAY_AWAY_ONLY"].get("source", {})
    all_requests_attempted = all(
        acquired[label].get("attempt", {}).get("attempts", 0) > 0
        for label, _, _ in windows
    )
    successful_window_statuses = {
        "EXECUTED", "PARTIAL_LOW_SAMPLE", "UNKNOWN_NO_ELIGIBLE_MATCHES"
    }
    source_failure = any(
        acquired[label]["status"] not in successful_window_statuses
        for label, _, _ in windows
    )
    status = "EXECUTED" if target_met else (
        "EXECUTED_PARTIAL" if any_rows else (
            "SOURCE_FAILURE" if source_failure or not all_requests_attempted
            else "UNKNOWN_NO_ELIGIBLE_MATCHES"
        )
    )
    return {
        "status": status,
        "provider": "football-data.org v4",
        "provider_independence_status": "DISTINCT_PROVIDER_ENDPOINT_UNDERLYING_FEED_PROVENANCE_NOT_VERIFIED",
        "competition_code": competition_code,
        "fixture": {
            "match_id": str(fixture.get("id")),
            "home_team_id": home_id, "away_team_id": away_id,
            "home_team_name": (fixture.get("homeTeam") or {}).get("name"),
            "away_team_name": (fixture.get("awayTeam") or {}).get("name"),
            "kickoff_utc": _utc(fixture.get("utcDate")).isoformat(),
            "t10_cutoff_utc": cutoff.isoformat(),
            "fixture_retrieved_at_utc": fixture_retrieved.isoformat(),
            "fixture_source_id": fixture_source_id,
            "stadium_local_timezone_id": None,
            "stadium_local_timezone_status": "UNKNOWN_NOT_PROVEN_BY_CURRENT_FIXTURE_SOURCE",
        },
        "run1": {
            "home_all_venue": run1_home,
            "away_all_venue": run1_away,
        },
        "run2l": {
            "home_team_home": run2_home,
            "away_team_away": run2_away,
        },
        "sample_quality": {
            "target_per_window": 5, "actual_counts": counts,
            "status": "TARGET_MET" if target_met else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            "zero_sample_policy": "UNKNOWN_NO_ZERO_OR_DEFAULT_PADDING",
        },
        "independence_audit": {
            "four_independent_team_requests": all_requests_attempted,
            "four_team_requests_attempted": all_requests_attempted,
            "four_team_responses_successful": all(
                acquired[label].get("attempt", {}).get("status") == "SUCCESS"
                for label, _, _ in windows
            ),
            "distinct_acquisition_ids": len({
                acquired[label].get("acquisition_id") for label, _, _ in windows
                if acquired[label].get("acquisition_id")
            }) == 4,
            # Backward-compatible raw response equality flags; these do not
            # represent equality of the selected analytical windows.
            "run1_run2l_home_payload_same": bool(
                run1_home_source.get("payload_sha256")
                and run2_home_source.get("payload_sha256")
                and run1_home_source.get("payload_sha256") == run2_home_source.get("payload_sha256")
            ),
            "run1_run2l_away_payload_same": bool(
                run1_away_source.get("payload_sha256")
                and run2_away_source.get("payload_sha256")
                and run1_away_source.get("payload_sha256") == run2_away_source.get("payload_sha256")
            ),
            "run1_run2l_home_window_rows_same": bool(
                acquired["RUN1_HOME_ALL_VENUE"].get("window_payload_sha256")
                and acquired["RUN2L_HOME_HOME_ONLY"].get("window_payload_sha256")
                and acquired["RUN1_HOME_ALL_VENUE"]["window_payload_sha256"] == acquired["RUN2L_HOME_HOME_ONLY"]["window_payload_sha256"]
            ),
            "run1_run2l_away_window_rows_same": bool(
                acquired["RUN1_AWAY_ALL_VENUE"].get("window_payload_sha256")
                and acquired["RUN2L_AWAY_AWAY_ONLY"].get("window_payload_sha256")
                and acquired["RUN1_AWAY_ALL_VENUE"]["window_payload_sha256"] == acquired["RUN2L_AWAY_AWAY_ONLY"]["window_payload_sha256"]
            ),
            "window_scope_audit": {
                label: {"scope": acquired[label].get("source", {}).get("window_scope"),
                        "match_ids": acquired[label].get("window_match_ids", []),
                        "window_sha256": acquired[label].get("window_payload_sha256"),
                        "sample_count": len(acquired[label].get("rows", []))}
                for label, _, _ in windows
            },
            "shared_match_id_overlap_count": len(run1_ids & run2_ids),
            "windows_blended": False,
        },
        "source_ledger": source_ledger,
        "rejected_rows": {
            label: acquired[label].get("rejected_rows", {})
            for label, _, _ in windows
        },
        "t10_gate": {
            "cutoff_utc": cutoff.isoformat(),
            "fixture_schedule_retrieved_before_cutoff": fixture_retrieved <= cutoff,
            "all_successful_team_responses_before_cutoff": all(
                acquired[label].get("status") in {"EXECUTED", "PARTIAL_LOW_SAMPLE",
                                                  "UNKNOWN_NO_ELIGIBLE_MATCHES"}
                for label, _, _ in windows
            ),
            "stadium_local_timezone_proof": "UNKNOWN_NOT_ACQUIRED",
            "overall_t10_acceptance": "UTC_CUTOFF_ONLY_NOT_FULL_STADIUM_LOCAL_T10_ACCEPTANCE",
        },
        "consumer_status": "NOT_CONSUMED_DIAGNOSTIC_ONLY",
        "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
        "xg_training_status": "BLOCKED_RESULT_PUBLICATION_TIME_UNKNOWN",
        "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        "limitations": [
            "Raw API response hashes can legitimately match across separate scopes; selected-window hashes and match IDs are the authoritative scope comparison.",
            "Provider source identity is not proof of underlying upstream feed independence.",
            "Results-only source; no xG, shots, event chains, lineups, player minutes, injuries or coach/tactical facts.",
            "Provider history has no per-result publication timestamp; not eligible for chronological xG training.",
            "Free-tier competition coverage and rate limits may vary.",
            "This acquisition does not capture a stadium-local T-10 lineup or odds snapshot.",
        ],
    }
