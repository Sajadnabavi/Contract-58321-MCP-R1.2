from __future__ import annotations

import json
import httpx

from contract58321_amd306_result_availability import ResultAvailabilityError, verify_match_result_availability


def _client(history, snapshot, history_status=200, snapshot_status=200):
    def handler(request):
        if request.url.host == "api.github.com":
            return httpx.Response(history_status, json=history)
        return httpx.Response(snapshot_status, json=snapshot)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_exact_score_in_earliest_complete_revision_proves_availability():
    history = [
        {"sha": "new", "commit": {"committer": {"date": "2025-03-01T00:00:00Z"}}},
        {"sha": "old", "commit": {"committer": {"date": "2025-02-01T00:00:00Z"}}},
    ]
    snapshot = [{"match_id": 42, "home_score": 2, "away_score": 1}]
    with _client(history, snapshot) as client:
        result = verify_match_result_availability(
            client, competition_id=11, season_id=22, match_id=42,
            expected_home_score=2, expected_away_score=1)
    assert result["status"] == "RESULT_PRESENT_IN_EARLIEST_PATH_REVISION_BUT_PUBLICATION_TIME_UNKNOWN"
    assert result["available_at_utc"] is None
    assert result["commit_metadata_timestamp_utc"] == "2025-02-01T00:00:00+00:00"
    assert result["proof_commit"] == "old"


def test_score_missing_in_earliest_revision_stays_unknown():
    history = [{"sha": "old", "commit": {"committer": {"date": "2025-02-01T00:00:00Z"}}}]
    snapshot = [{"match_id": 42, "home_score": None, "away_score": None}]
    with _client(history, snapshot) as client:
        result = verify_match_result_availability(
            client, competition_id=11, season_id=22, match_id=42,
            expected_home_score=2, expected_away_score=1)
    assert result["available_at_utc"] is None
    assert result["status"] == "UNKNOWN_FINAL_SCORE_NOT_PROVEN_IN_OLDEST_REVISION"


def test_http_failure_does_not_substitute_retrieval_time():
    with _client([], [], history_status=403) as client:
        result = verify_match_result_availability(
            client, competition_id=11, season_id=22, match_id=42,
            expected_home_score=2, expected_away_score=1)
    assert result["available_at_utc"] is None
    assert result["status"] == "UNKNOWN_HISTORY_HTTP_403"


def test_rejects_boolean_score_and_invalid_identifiers():
    with _client([], []) as client:
        try:
            verify_match_result_availability(
                client, competition_id=11, season_id=22, match_id=42,
                expected_home_score=True, expected_away_score=1)
        except ResultAvailabilityError:
            pass
        else:
            raise AssertionError("boolean score must be rejected")
    with _client([], []) as client:
        try:
            verify_match_result_availability(
                client, competition_id=0, season_id=22, match_id=42,
                expected_home_score=2, expected_away_score=1)
        except ResultAvailabilityError:
            pass
        else:
            raise AssertionError("zero competition ID must be rejected")
