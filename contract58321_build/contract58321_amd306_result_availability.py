"""AMD306: conservative publication-time proof for historical match results.

The earliest complete GitHub path revision is inspected for the exact final score.
Git commit metadata dates are NOT server-side publication timestamps, so this
module never emits available_at_utc. Retrieval time is never substituted.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

import httpx

API = "https://api.github.com/repos/hudl/open-data/commits"
RAW = "https://raw.githubusercontent.com/hudl/open-data"


class ResultAvailabilityError(ValueError):
    pass


def _utc(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ResultAvailabilityError("commit timestamp is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ResultAvailabilityError("commit timestamp is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ResultAvailabilityError("commit timestamp must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _score(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def verify_match_result_availability(
    client: httpx.Client,
    *,
    competition_id: int,
    season_id: int,
    match_id: str | int,
    expected_home_score: int,
    expected_away_score: int,
    max_pages: int = 10,
) -> dict[str, Any]:
    """Prove exact result availability from the earliest complete file revision.

    This does NOT prove kickoff time. It proves only that the exact score was
    already present in the earliest revision in the complete path history.
    """
    if any(isinstance(v, bool) or not isinstance(v, int) or v <= 0
           for v in (competition_id, season_id)):
        raise ResultAvailabilityError("competition_id and season_id must be positive integers")
    if _score(expected_home_score) is None or _score(expected_away_score) is None:
        raise ResultAvailabilityError("expected scores must be non-negative integers")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= 10:
        raise ResultAvailabilityError("max_pages must be between 1 and 10")

    path = f"data/matches/{competition_id}/{season_id}.json"
    history_url = f"{API}?path={path}&per_page=100"
    commits: list[Mapping[str, Any]] = []
    page = 1
    try:
        while page <= max_pages:
            response = client.get(
                history_url + f"&page={page}",
                headers={"Accept": "application/vnd.github+json",
                         "X-GitHub-Api-Version": "2022-11-28",
                         "User-Agent": "Contract58321/AMD306"},
            )
            if response.status_code != 200:
                return {"available_at_utc": None, "status": f"UNKNOWN_HISTORY_HTTP_{response.status_code}",
                        "proof_url": history_url, "proof_commit": None}
            payload = response.json()
            if not isinstance(payload, list):
                return {"available_at_utc": None, "status": "UNKNOWN_INVALID_HISTORY_PAYLOAD",
                        "proof_url": history_url, "proof_commit": None}
            if any(not isinstance(item, Mapping) for item in payload):
                return {"available_at_utc": None, "status": "UNKNOWN_INVALID_COMMIT_ENTRY",
                        "proof_url": history_url, "proof_commit": None}
            commits.extend(payload)
            if len(payload) < 100:
                break
            page += 1
        else:
            return {"available_at_utc": None, "status": "UNKNOWN_HISTORY_PAGINATION_LIMIT",
                    "proof_url": history_url, "proof_commit": None}

        if not commits:
            return {"available_at_utc": None, "status": "UNKNOWN_EMPTY_HISTORY",
                    "proof_url": history_url, "proof_commit": None}

        oldest = commits[-1]
        commit_sha = oldest.get("sha")
        commit_obj = oldest.get("commit") or {}
        committer = commit_obj.get("committer") or {}
        published = _utc(committer.get("date"))
        if not isinstance(commit_sha, str) or not commit_sha:
            return {"available_at_utc": None, "status": "UNKNOWN_OLDEST_COMMIT_SHA_MISSING",
                    "proof_url": history_url, "proof_commit": None}

        snapshot_url = f"{RAW}/{commit_sha}/{path}"
        snapshot_response = client.get(
            snapshot_url,
            headers={"User-Agent": "Contract58321/AMD306"},
        )
        if snapshot_response.status_code != 200:
            return {"available_at_utc": None,
                    "status": f"UNKNOWN_OLDEST_SNAPSHOT_HTTP_{snapshot_response.status_code}",
                    "proof_url": snapshot_url, "proof_commit": commit_sha}
        snapshot = snapshot_response.json()
        if not isinstance(snapshot, list):
            return {"available_at_utc": None, "status": "UNKNOWN_INVALID_OLDEST_SNAPSHOT",
                    "proof_url": snapshot_url, "proof_commit": commit_sha}
        target = next((row for row in snapshot
                       if isinstance(row, Mapping)
                       and str(row.get("match_id")) == str(match_id)), None)
        if target is None:
            return {"available_at_utc": None, "status": "UNKNOWN_MATCH_ABSENT_FROM_OLDEST_REVISION",
                    "proof_url": snapshot_url, "proof_commit": commit_sha}
        home = _score(target.get("home_score"))
        away = _score(target.get("away_score"))
        if home != expected_home_score or away != expected_away_score:
            return {"available_at_utc": None,
                    "status": "UNKNOWN_FINAL_SCORE_NOT_PROVEN_IN_OLDEST_REVISION",
                    "proof_url": snapshot_url, "proof_commit": commit_sha}
        return {
            "available_at_utc": None,
            "commit_metadata_timestamp_utc": published.isoformat(),
            "status": "RESULT_PRESENT_IN_EARLIEST_PATH_REVISION_BUT_PUBLICATION_TIME_UNKNOWN",
            "proof_url": snapshot_url,
            "history_url": history_url,
            "proof_commit": commit_sha,
            "score": {"home": home, "away": away},
            "semantics": "EXACT_SCORE_PRESENT_IN_EARLIEST_COMPLETE_PATH_REVISION; GIT_COMMIT_DATE_IS_NOT_SERVER_PUBLICATION_TIME; TRAINING_AVAILABILITY_REMAINS_UNKNOWN",
        }
    except (httpx.TimeoutException, httpx.TransportError, ValueError, TypeError, KeyError) as exc:
        return {"available_at_utc": None, "status": "UNKNOWN_PUBLICATION_PROOF_UNAVAILABLE",
                "proof_url": history_url, "proof_commit": None,
                "error_class": type(exc).__name__}
