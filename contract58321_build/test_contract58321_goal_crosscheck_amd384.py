import pytest

from contract58321_goal_crosscheck import GoalCrosscheckError, crosscheck_goal_sequences


def _envelope(provider, origin, source, minute=31, side="home", score=(1, 0)):
    return {
        "provider": provider, "origin_id": origin, "source_id": source,
        "payload_sha256": "a" * 64, "retrieved_at_utc": "2027-01-02T00:00:00Z",
        "fixture": {
            "kickoff_utc": "2026-12-20T15:00:00Z",
            "home_name": "Home FC", "away_name": "Away FC",
            "final_score": {"home": 1, "away": 0},
        },
        "events": [{"type": "goal", "minute": minute, "team_side": side,
                    "score_home": score[0], "score_away": score[1]}],
    }


def test_independent_sources_crosscheck_goal_sequence_without_full_timeline_promotion():
    result = crosscheck_goal_sequences(
        _envelope("OpenLigaDB", "api.openligadb.de", "oldb:match:1"),
        _envelope("API-Football", "v3.football.api-sports.io", "apif:fixture:2", minute=32),
    )
    assert result["status"] == "REAL_VALID_CROSSCHECKED"
    assert result["release_to_engine"] is True
    assert result["events_complete"] is False
    assert len(result["source_ids"]) == 2


def test_same_provider_or_origin_is_not_independent():
    first = _envelope("OpenLigaDB", "api.openligadb.de", "oldb:1")
    second = _envelope("OpenLigaDB", "api.openligadb.de", "oldb:2")
    with pytest.raises(GoalCrosscheckError, match="distinct providers"):
        crosscheck_goal_sequences(first, second)


def test_conflicting_score_progression_fails_closed():
    first = _envelope("OpenLigaDB", "api.openligadb.de", "oldb:1")
    second = _envelope("API-Football", "api-sports.io", "apif:2", side="away", score=(0, 1))
    result = crosscheck_goal_sequences(first, second)
    assert result["status"] == "CONFLICT_UNRESOLVED"
    assert result["release_to_engine"] is False


def test_fixture_identity_mismatch_fails_closed():
    first = _envelope("OpenLigaDB", "api.openligadb.de", "oldb:1")
    second = _envelope("API-Football", "api-sports.io", "apif:2")
    second["fixture"]["away_name"] = "Different FC"
    result = crosscheck_goal_sequences(first, second)
    assert result["status"] == "FIXTURE_IDENTITY_CONFLICT"
    assert result["release_to_engine"] is False


def test_invalid_provenance_and_bad_goal_sequence_are_rejected():
    first = _envelope("OpenLigaDB", "api.openligadb.de", "oldb:1")
    second = _envelope("API-Football", "api-sports.io", "apif:2")
    second["payload_sha256"] = "not-a-hash"
    with pytest.raises(GoalCrosscheckError, match="SHA-256"):
        crosscheck_goal_sequences(first, second)
    second["payload_sha256"] = "b" * 64
    second["events"][0]["score_home"] = 2
    with pytest.raises(GoalCrosscheckError, match="increment exactly one"):
        crosscheck_goal_sequences(first, second)
