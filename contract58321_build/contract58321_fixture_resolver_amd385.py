"""AMD385: conservative OpenLigaDB ↔ API-Football fixture resolver and goal cross-check."""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json
import unicodedata
from typing import Any, Mapping
from urllib.parse import urlparse
from contract58321_api_football_goal_adapter import ApiFootballGoalAdapterError, fetch_api_football_goal_envelope
from contract58321_goal_crosscheck import crosscheck_goal_sequences


class FixtureResolutionError(ValueError):
    pass


def _utc(value: Any) -> datetime:
    if not isinstance(value, str):
        raise FixtureResolutionError("fixture kickoff must be an ISO-8601 string")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FixtureResolutionError("fixture kickoff is invalid") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise FixtureResolutionError("fixture kickoff must include timezone")
    return dt.astimezone(timezone.utc)


def _norm(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FixtureResolutionError("both canonical team names are required")
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _score(value: Any) -> tuple[int, int]:
    if not isinstance(value, Mapping):
        raise FixtureResolutionError("verified full-time score is required")
    home, away = value.get("home"), value.get("away")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (home, away)):
        raise FixtureResolutionError("full-time score must be non-negative integers")
    return home, away


def resolve_api_football_fixture(client: Any, *, base_url: str, api_key: str,
                                 kickoff_utc: str, home_name: str, away_name: str,
                                 final_score: Mapping[str, Any],
                                 kickoff_tolerance_minutes: int = 10) -> dict[str, Any]:
    """Resolve exactly one API-Football fixture; ambiguous candidates fail closed."""
    kickoff = _utc(kickoff_utc)
    home, away = _norm(home_name), _norm(away_name)
    expected_score = _score(final_score)
    if (isinstance(kickoff_tolerance_minutes, bool) or not isinstance(kickoff_tolerance_minutes, int)
            or not 0 <= kickoff_tolerance_minutes <= 30):
        raise FixtureResolutionError("kickoff tolerance must be 0..30 minutes")
    parsed = urlparse(base_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise FixtureResolutionError("API-Football base URL must be HTTPS")
    try:
        response = client.get(base_url.rstrip("/") + "/fixtures",
                              headers={"x-apisports-key": api_key},
                              params={"date": kickoff.date().isoformat(), "timezone": "UTC"})
        response.raise_for_status()
        raw, payload = bytes(response.content), response.json()
    except Exception as exc:
        raise FixtureResolutionError(f"API_FOOTBALL_FIXTURE_LOOKUP_FAILED:{type(exc).__name__}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), list) or payload.get("errors"):
        raise FixtureResolutionError("API_FOOTBALL_FIXTURE_LOOKUP_SCHEMA_OR_PROVIDER_ERROR")
    candidates, rejected = [], {"team_identity": 0, "kickoff": 0, "not_finished": 0, "score": 0}
    for row in payload["response"]:
        if not isinstance(row, Mapping):
            continue
        teams, fd = row.get("teams") or {}, row.get("fixture") or {}
        ah, aa = teams.get("home") or {}, teams.get("away") or {}
        try:
            if _norm(ah.get("name")) != home or _norm(aa.get("name")) != away:
                rejected["team_identity"] += 1
                continue
            api_kickoff = _utc(fd.get("date"))
            delta = abs((api_kickoff-kickoff).total_seconds()) / 60
            if delta > kickoff_tolerance_minutes:
                rejected["kickoff"] += 1
                continue
            status = (fd.get("status") or {}).get("short")
            if status not in {"FT", "AET", "PEN"}:
                rejected["not_finished"] += 1
                continue
            goals = row.get("goals") or {}
            score = (goals.get("home"), goals.get("away"))
            if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in score) or score != expected_score:
                rejected["score"] += 1
                continue
            fid, hid, aid = fd.get("id"), ah.get("id"), aa.get("id")
            if any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in (fid, hid, aid)) or hid == aid:
                continue
            candidates.append({"fixture_id": fid, "home_team_id": hid, "away_team_id": aid,
                               "api_kickoff_utc": api_kickoff.isoformat(), "kickoff_delta_minutes": delta,
                               "status": status, "score": {"home": score[0], "away": score[1]}})
        except FixtureResolutionError:
            continue
    return {
        "status": "NO_MATCH" if not candidates else "AMBIGUOUS_MATCH" if len(candidates) != 1 else "RESOLVED_UNIQUE",
        "release_to_engine": False, "candidate_count": len(candidates),
        "candidate": candidates[0] if len(candidates) == 1 else None,
        "rejected_counts": rejected, "lookup_payload_sha256": sha256(raw).hexdigest(),
        "provider": "API-Football", "origin_id": parsed.hostname.lower(),
        "lookup_retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def crosscheck_openligadb_match(client: Any, *, api_base_url: str, api_key: str,
                                 openligadb_match: Mapping[str, Any],
                                 kickoff_tolerance_minutes: int = 10,
                                 goal_minute_tolerance: int = 2,
                                 snapshot_payload_sha256: str | None = None) -> dict[str, Any]:
    """Resolve one finished OpenLigaDB record in API-Football and compare goal sequences."""
    if not isinstance(openligadb_match, Mapping):
        raise FixtureResolutionError("OpenLigaDB match record is required")
    match_id = openligadb_match.get("match_id")
    if match_id in (None, "") or not openligadb_match.get("finished"):
        raise FixtureResolutionError("finished OpenLigaDB match ID is required")
    home_row, away_row = openligadb_match.get("home_team") or {}, openligadb_match.get("away_team") or {}
    home, away = home_row.get("name"), away_row.get("name")
    score = openligadb_match.get("full_time_score")
    expected = _score(score)
    canonical = {"kickoff_utc": _utc(openligadb_match.get("kickoff")).isoformat(),
                 "home_name": home, "away_name": away,
                 "final_score": {"home": expected[0], "away": expected[1]}}
    from contract58321_openligadb import normalize_goal_events
    normalized = normalize_goal_events({
        "home_team_id": home_row.get("id"), "away_team_id": away_row.get("id"),
        "full_time_score": score, "goal_events": openligadb_match.get("goals"),
    })
    if normalized.get("status") != "GOAL_SEQUENCE_COMPLETE":
        return {"status": "OPENLIGADB_GOAL_SEQUENCE_INVALID", "release_to_engine": False,
                "reason": normalized.get("reason"), "events_complete": False}
    primary_events = [{
        "type": "goal", "minute": e["minute"],
        "team_side": "home" if str(e["team_id"]) == str(home_row.get("id")) else "away",
        "score_home": e["score_home"], "score_away": e["score_away"],
    } for e in normalized["events"]]
    # A per-match raw HTTP body is not present in the normalized team_form row.
    # Prefer the enclosing OpenLigaDB response hash when the caller supplies it;
    # otherwise explicitly label the deterministic normalized-record digest.
    raw_snapshot_hash = snapshot_payload_sha256 or openligadb_match.get("snapshot_payload_sha256")
    hash_kind = "RAW_HTTP_RESPONSE_SHA256" if raw_snapshot_hash else "NORMALIZED_MATCH_RECORD_SHA256"
    source_hash = raw_snapshot_hash or sha256(
        json.dumps(openligadb_match, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                   default=str).encode("utf-8")).hexdigest()
    if not isinstance(source_hash, str) or len(source_hash) != 64:
        raise FixtureResolutionError("OpenLigaDB source hash must be a SHA-256 digest")
    primary = {
        "provider": "OpenLigaDB", "origin_id": "api.openligadb.de",
        "source_id": str(openligadb_match.get("goal_events_source_id") or f"openligadb:match:{match_id}:goal-events"),
        "retrieved_at_utc": openligadb_match.get("retrieved_at_utc") or datetime.now(timezone.utc).isoformat(),
        "payload_sha256": source_hash, "payload_hash_kind": hash_kind,
        "fixture": canonical, "events": primary_events,
    }
    resolution = resolve_api_football_fixture(
        client, base_url=api_base_url, api_key=api_key, kickoff_utc=canonical["kickoff_utc"],
        home_name=home, away_name=away, final_score=canonical["final_score"],
        kickoff_tolerance_minutes=kickoff_tolerance_minutes)
    if resolution["status"] != "RESOLVED_UNIQUE":
        return {"status": resolution["status"], "release_to_engine": False,
                "fixture_resolution": resolution, "events_complete": False}
    candidate = resolution["candidate"]
    try:
        secondary = fetch_api_football_goal_envelope(
            client, base_url=api_base_url, api_key=api_key, fixture_id=candidate["fixture_id"],
            fixture=canonical, home_team_id=candidate["home_team_id"], away_team_id=candidate["away_team_id"])
    except ApiFootballGoalAdapterError as exc:
        return {"status": "SECOND_PROVIDER_EVENT_UNAVAILABLE", "release_to_engine": False,
                "fixture_resolution": resolution, "reason": str(exc), "events_complete": False}
    result = crosscheck_goal_sequences(primary, secondary, minute_tolerance=goal_minute_tolerance)
    return {**result, "fixture_resolution": resolution,
            # Preserve the exact source envelopes for AMD387. A ledger row alone
            # is not sufficient to reconstruct or validate a goal sequence.
            "primary_envelope": primary, "secondary_envelope": secondary,
            "primary_source_id": primary["source_id"],
            "primary_payload_sha256": primary["payload_sha256"],
            "primary_provider_retrieved_at_utc": primary["retrieved_at_utc"],
            "primary_payload_hash_kind": primary["payload_hash_kind"],
            "secondary_source_id": secondary["source_id"],
            "secondary_payload_sha256": secondary["payload_sha256"],
            "secondary_record_sha256": secondary["record_sha256"],
            "secondary_origin_id": secondary["origin_id"],
            "secondary_provider_retrieved_at_utc": secondary["retrieved_at_utc"],
            "secondary_payload_hash_kind": "RAW_HTTP_RESPONSE_SHA256",
            "lookup_retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "events_complete": False,
            "scope": "GOAL_SEQUENCE_ONLY; other event classes remain UNKNOWN"}
