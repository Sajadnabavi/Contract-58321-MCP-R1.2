"""AMD305 historical xG collector for StatsBomb Open Data.

This is a free, keyless, historical-only adapter. It does not claim complete
league coverage, exact kickoff times, publication timestamps, or live T-10.
Run1 and Run2-L are fetched in separate passes; missing shot xG remains None.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from hashlib import sha256
import json
import math
import time
from typing import Any, Mapping

import httpx

from contract58321_amd306_result_availability import verify_match_result_availability

BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"
PROVIDER = "StatsBomb Open Data"


class HistoricalXGError(ValueError):
    pass


def _utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise HistoricalXGError("kickoff_utc must be timezone-aware ISO-8601")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HistoricalXGError("kickoff_utc is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise HistoricalXGError("kickoff_utc must include a timezone")
    return parsed.astimezone(timezone.utc)


def _digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _first_commit_metadata(client: httpx.Client, match_id: str) -> tuple[str | None, str | None, str]:
    """Return GitHub commit metadata only; it is NOT a publication timestamp.

    A bounded, complete path history is required. Even when the earliest
    commit date is found, server-side publication/availability remains UNKNOWN.
    """
    path = f"data/events/{match_id}.json"
    url = f"https://api.github.com/repos/hudl/open-data/commits?path={path}&per_page=100"
    dates = []
    page = 1
    try:
        while page <= 10:
            response = client.get(
                url + f"&page={page}",
                headers={"Accept": "application/vnd.github+json",
                         "X-GitHub-Api-Version": "2022-11-28",
                         "User-Agent": "Contract58321/AMD306"},
            )
            if response.status_code != 200:
                return None, None, f"GITHUB_COMMIT_HISTORY_HTTP_{response.status_code}"
            payload = response.json()
            if not isinstance(payload, list):
                return None, None, "GITHUB_COMMIT_HISTORY_INVALID_PAYLOAD"
            for item in payload:
                commit = (item.get("commit") or {}) if isinstance(item, Mapping) else {}
                committer = commit.get("committer") or {}
                stamp = committer.get("date")
                if not stamp:
                    return None, None, "GITHUB_COMMIT_TIMESTAMP_MISSING"
                parsed = _utc(stamp)
                dates.append(parsed)
            if len(payload) < 100:
                if not dates:
                    return None, None, "GITHUB_COMMIT_HISTORY_EMPTY"
                oldest = min(dates)
                return oldest.isoformat(), url, "GITHUB_COMMIT_METADATA_ONLY_NOT_PUBLICATION_PROOF"
            page += 1
        return None, None, "GITHUB_COMMIT_HISTORY_PAGINATION_LIMIT"
    except (httpx.TimeoutException, httpx.TransportError, ValueError, TypeError):
        return None, None, "GITHUB_COMMIT_HISTORY_UNAVAILABLE"


def _get_json(client: httpx.Client, path: str, *, retries: int = 2):
    url = BASE + "/" + path.lstrip("/")
    last_error = None
    for attempt in range(retries + 1):
        try:
            response = client.get(url, headers={"User-Agent": "Contract58321/AMD305"})
            if response.status_code == 429 or 500 <= response.status_code < 600:
                last_error = f"HTTP_{response.status_code}"
                if attempt < retries:
                    time.sleep(0.15 * (attempt + 1))
                    continue
                raise HistoricalXGError(last_error)
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                raise HistoricalXGError("INVALID_JSON") from exc
            if isinstance(payload, dict) and payload.get("errors"):
                raise HistoricalXGError("PROVIDER_ERROR_ENVELOPE")
            return payload, _digest(response.content), datetime.now(timezone.utc).isoformat(), url
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = type(exc).__name__
            if attempt < retries:
                time.sleep(0.15 * (attempt + 1))
                continue
            raise HistoricalXGError(last_error) from exc
    raise HistoricalXGError(str(last_error or "SOURCE_UNAVAILABLE"))


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _match_teams(row: Mapping[str, Any]) -> tuple[str, str]:
    home = row.get("home_team") or {}
    away = row.get("away_team") or {}
    return str(home.get("home_team_name") or ""), str(away.get("away_team_name") or "")


def _shot_summary(events: Any, team_name: str, opponent_name: str) -> dict[str, Any]:
    if not isinstance(events, list):
        return {"xg_for": None, "xg_against": None, "shots_for": None,
                "shots_against": None, "status": "UNKNOWN_INVALID_EVENT_PAYLOAD"}
    own, opp = [], []
    own_missing = opp_missing = False
    for event in events:
        if not isinstance(event, Mapping) or _norm((event.get("type") or {}).get("name")) != "shot":
            continue
        side = _norm((event.get("team") or {}).get("name"))
        shot = event.get("shot") or {}
        value = shot.get("statsbomb_xg")
        if side == _norm(team_name):
            own.append(value)
            own_missing = own_missing or value is None
        elif side == _norm(opponent_name):
            opp.append(value)
            opp_missing = opp_missing or value is None
    def total(values, missing):
        if not values or missing:
            return None
        numbers = []
        for value in values:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            value = float(value)
            if not math.isfinite(value) or not 0 <= value <= 1:
                return None
            numbers.append(value)
        return round(sum(numbers), 6)
    xgf, xga = total(own, own_missing), total(opp, opp_missing)
    status = "VERIFIED_SHOT_XG" if xgf is not None and xga is not None else "PARTIAL_SHOT_XG_COVERAGE"
    return {"xg_for": xgf, "xg_against": xga, "shots_for": len(own),
            "shots_against": len(opp), "status": status}


def _real_score(value: Any):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _one_run(client: httpx.Client, *, run_id: str, home_team: str, away_team: str,
             cutoff_date: date, competition_name: str, season_name: str,
             max_matches: int) -> dict[str, Any]:
    # Separate catalogue + season-index fetches for each run are intentional.
    catalogue, cat_hash, cat_time, cat_url = _get_json(client, "competitions.json")
    if not isinstance(catalogue, list):
        raise HistoricalXGError("competitions catalogue is not a list")
    selected = []
    for item in catalogue:
        if not isinstance(item, Mapping):
            continue
        comp = str(item.get("competition_name") or "")
        season = str(item.get("season_name") or "")
        if competition_name and _norm(competition_name) not in _norm(comp):
            continue
        if season_name and _norm(season_name) not in _norm(season):
            continue
        cid, sid = item.get("competition_id"), item.get("season_id")
        if isinstance(cid, int) and isinstance(sid, int):
            selected.append((cid, sid, comp, season))
    if not selected:
        return {"status": "UNKNOWN_COMPETITION_OR_SEASON_NOT_IN_CATALOGUE",
                "run_id": run_id, "windows": {}, "source_ledger": []}
    windows_spec = {
        "home": (home_team, None, "run1_home_all_venue" if run_id == "RUN1" else "run2l_home_home"),
        "away": (away_team, None, "run1_away_all_venue" if run_id == "RUN1" else "run2l_away_away"),
    }
    candidates = {"home": [], "away": []}
    ledger = [{"source_id": f"statsbomb:{run_id}:competitions", "provider": PROVIDER,
               "url": cat_url, "retrieved_at_utc": cat_time, "payload_sha256": cat_hash}]
    season_snapshots = []
    for cid, sid, comp, season in selected:
        matches, digest, retrieved, url = _get_json(client, f"matches/{cid}/{sid}.json")
        if not isinstance(matches, list):
            continue
        season_snapshots.append({"competition_id": cid, "season_id": sid,
                                 "competition": comp, "season": season,
                                 "payload_sha256": digest})
        ledger.append({"source_id": f"statsbomb:{run_id}:matches:{cid}:{sid}",
                       "provider": PROVIDER, "url": url, "retrieved_at_utc": retrieved,
                       "payload_sha256": digest})
        for row in matches:
            if not isinstance(row, Mapping):
                continue
            match_date_text = str(row.get("match_date") or "")
            try:
                match_day = date.fromisoformat(match_date_text)
            except ValueError:
                continue
            # Date-only rows on the fixture date are excluded conservatively.
            if match_day >= cutoff_date:
                continue
            hn, an = _match_teams(row)
            match_id = row.get("match_id")
            if not isinstance(match_id, int) or match_id <= 0:
                continue
            for side, team in (
                ("home", home_team),
                ("away", away_team),
            ):
                # Each side's recent form is against its actual historical opponents,
                # not restricted to the other team in the upcoming fixture.
                team_norm = _norm(team)
                if team_norm not in {_norm(hn), _norm(an)}:
                    continue
                actual_venue = "home" if team_norm == _norm(hn) else "away"
                if run_id == "RUN2L" and actual_venue != ("home" if side == "home" else "away"):
                    continue
                opponent_name = an if actual_venue == "home" else hn
                if not opponent_name or _norm(opponent_name) == team_norm:
                    continue
                candidates[side].append({
                    "match_id": str(match_id), "match_date": match_date_text,
                    "kickoff_time_status": "UNKNOWN_DATE_ONLY_SOURCE",
                    "team_name": team, "opponent_name": opponent_name, "venue": actual_venue,
                    "goals_for": _real_score(row.get("home_score") if actual_venue == "home" else row.get("away_score")),
                    "goals_against": _real_score(row.get("away_score") if actual_venue == "home" else row.get("home_score")),
                    "competition_id": cid, "season_id": sid,
                    "competition_name": comp, "season_name": season,
                })
    out_windows = {}
    for side, (team, _, window_name) in windows_spec.items():
        rows = sorted(candidates[side], key=lambda x: (x["match_date"], x["match_id"]), reverse=True)
        unique, seen = [], set()
        for row in rows:
            if row["match_id"] not in seen:
                unique.append(row); seen.add(row["match_id"])
        unique = unique[:max_matches]
        enriched = []
        for row in unique:
            events, event_hash, retrieved, event_url = _get_json(client, f"events/{row['match_id']}.json")
            commit_metadata_at, history_url, commit_metadata_status = _first_commit_metadata(client, row["match_id"])
            result_proof = {"available_at_utc": None, "status": "UNKNOWN_SCORE_OR_ID_MISSING",
                            "proof_url": None, "proof_commit": None}
            if row["goals_for"] is not None and row["goals_against"] is not None:
                home_score = row["goals_for"] if row["venue"] == "home" else row["goals_against"]
                away_score = row["goals_against"] if row["venue"] == "home" else row["goals_for"]
                result_proof = verify_match_result_availability(
                    client, competition_id=row["competition_id"], season_id=row["season_id"],
                    match_id=row["match_id"], expected_home_score=home_score,
                    expected_away_score=away_score)
            opponent = row["opponent_name"]
            summary = _shot_summary(events, team, opponent)
            source_id = f"statsbomb:{run_id}:match:{row['match_id']}:events"
            result_source_id = f"statsbomb:{run_id}:match-index:{row['competition_id']}:{row['season_id']}:{row['match_id']}"
            ledger.append({"source_id": source_id, "provider": PROVIDER,
                           "url": event_url, "retrieved_at_utc": retrieved,
                           "commit_metadata_timestamp_utc": commit_metadata_at,
                           "publication_proof_url": history_url,
                           "publication_status": "UNKNOWN_GITHUB_COMMIT_METADATA_IS_NOT_SERVER_PUBLICATION_TIME",
                           "payload_sha256": event_hash})
            ledger.append({"source_id": result_source_id, "provider": PROVIDER,
                           "url": result_proof.get("proof_url"),
                           "published_at_utc": result_proof.get("available_at_utc"),
                           "commit_metadata_timestamp_utc": result_proof.get("commit_metadata_timestamp_utc"),
                           "publication_status": result_proof.get("status"),
                           "proof_commit": result_proof.get("proof_commit"),
                           "target_score": result_proof.get("score")})
            enriched.append({**row, **summary, "source_id": source_id,
                             "result_source_id": result_source_id,
                             "evidence_record_id": f"{run_id}:{row['match_id']}:{event_hash[:16]}",
                             "available_at_utc": result_proof.get("available_at_utc"),
                             "result_available_at_utc": result_proof.get("available_at_utc"),
                             "result_availability_status": result_proof.get("status"),
                             "result_availability_proof_url": result_proof.get("proof_url"),
                             "xg_available_at_utc": None,
                             "published_at_utc": None,
                             "event_commit_metadata_timestamp_utc": commit_metadata_at,
                             "publication_status": "UNKNOWN_GITHUB_COMMIT_METADATA_IS_NOT_SERVER_PUBLICATION_TIME",
                             "kickoff_utc": None,
                             "kickoff_utc_status": "UNKNOWN_DATE_ONLY_SOURCE_NO_TIMEZONE_PROOF",
                             "availability_status": "RESULT_LABEL_AVAILABILITY_PROVEN" if result_proof.get("available_at_utc") else "RESULT_LABEL_AVAILABILITY_UNKNOWN",
                             "availability_semantics": "RESULT_PUBLICATION_TIME_UNKNOWN; GITHUB_COMMIT_METADATA_IS_NOT_SERVER_PUBLICATION_TIME; KICKOFF_UTC_REMAINS_UNKNOWN",
                             "evidence_class": "REAL_PUBLIC_HISTORICAL_DATA"})
        out_windows[window_name] = {
            "status": "ACQUIRED" if len(enriched) >= 5 else "PARTIAL_LOW_SAMPLE" if enriched else "UNKNOWN_NO_MATCHES",
            "sample_count": len(enriched), "target_count": 5, "matches": enriched,
            "xg_complete_count": sum(x["status"] == "VERIFIED_SHOT_XG" for x in enriched),
            "date_precision": "DATE_ONLY; SAME_DAY_MATCHES_EXCLUDED",
        }
    return {"status": "EXECUTED" if all(x["sample_count"] >= 5 for x in out_windows.values()) else "EXECUTED_PARTIAL",
            "run_id": run_id, "windows": out_windows, "source_ledger": ledger,
            "catalogue_sha256": cat_hash, "season_snapshots": season_snapshots,
            "run_reacquisition": "FRESH_CATALOGUE_AND_MATCH_INDEX_REQUESTS"}


def collect_historical_xg_windows(*, home_team_name: str, away_team_name: str,
                                  kickoff_utc: str, competition_name: str,
                                  season_name: str, max_matches: int = 10,
                                  timeout_seconds: float = 20.0) -> dict[str, Any]:
    if not all(isinstance(x, str) and x.strip() for x in
               (home_team_name, away_team_name, competition_name, season_name)):
        raise HistoricalXGError("team names, competition_name and season_name are required")
    if _norm(home_team_name) == _norm(away_team_name):
        raise HistoricalXGError("home and away team names must differ")
    kickoff = _utc(kickoff_utc)
    if isinstance(max_matches, bool) or not isinstance(max_matches, int) or not 5 <= max_matches <= 20:
        raise HistoricalXGError("max_matches must be between 5 and 20")
    if not 1 <= timeout_seconds <= 60:
        raise HistoricalXGError("timeout_seconds must be between 1 and 60")
    # Two distinct clients ensure each run is a fresh independent provider pass.
    runs = {}
    for run_id in ("RUN1", "RUN2L"):
        with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
            runs[run_id] = _one_run(client, run_id=run_id, home_team=home_team_name,
                away_team=away_team_name, cutoff_date=kickoff.date(),
                competition_name=competition_name, season_name=season_name,
                max_matches=max_matches)
    ledger = [entry for run in runs.values() for entry in run.get("source_ledger", [])]
    return {
        "contract": "58321", "amendment": "AMD305",
        "module": "STATS BOMB OPEN DATA HISTORICAL SHOT_XG COLLECTOR",
        "status": "EXECUTED" if all(r.get("status") == "EXECUTED" for r in runs.values()) else "EXECUTED_PARTIAL",
        "fixture_cutoff_utc": kickoff.isoformat(),
        "run1": runs["RUN1"], "run2l": runs["RUN2L"],
        "source_ledger": ledger,
        "independence_audit": {
            "separate_http_clients": True, "separate_catalogue_fetches": True,
            "separate_season_match_index_fetches": True,
            "run1_run2l_acquisition_ids": {
                key: [x["source_id"] for x in runs[key].get("source_ledger", [])]
                for key in ("RUN1", "RUN2L")},
            "windows_blended": False,
        },
        "consumer_status": {
            "historical_xg_collection": "EXECUTED" if ledger else "UNKNOWN_NO_PROVIDER_DATA",
            "xg_training": "NOT_EXECUTED_RESULT_PUBLICATION_TIME_AND_EXACT_KICKOFF_UTC_NOT_PROVEN_FOR_CHRONOLOGICAL_BACKTEST",
            "four_engine_numeric_consumption": "NOT_EXECUTED_AMD306_REQUIRED",
            "prediction_release": "NOT_AUTHORIZED_BY_COLLECTOR",
        },
        "limitations": [
            "StatsBomb Open Data covers selected competitions/seasons, not all football.",
            "The public match index supplies date-only precision; same-day matches are excluded.",
            "AMD306 audits whether the exact score exists in the earliest complete season match-index revision. Git commit metadata time is not a server-side publication timestamp, so available_at_utc remains UNKNOWN. Exact kickoff UTC is also unproven; these rows remain ineligible for chronological xG training.",
            "Shot xG is UNKNOWN when the provider omits any shot xG value; missing values are never zero-filled.",
            "This collector does not itself construct or execute any of the four prediction engines.",
        ],
        "attribution": "Credit StatsBomb and comply with the upstream open-data repository terms.",
    }
