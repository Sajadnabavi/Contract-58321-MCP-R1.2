from contract58321_fixture_resolver_amd385 import (
    FixtureResolutionError, resolve_api_football_fixture, crosscheck_openligadb_match,
)
import pytest


class Response:
    def __init__(self, payload):
        import json
        self.content = json.dumps(payload).encode()
        self.payload = payload
    def raise_for_status(self): pass
    def json(self): return self.payload


class Client:
    def __init__(self, fixture_payload, event_payload=None):
        self.fixture_payload, self.event_payload = fixture_payload, event_payload or {"response": []}
        self.calls = []
    def get(self, url, headers=None, params=None):
        self.calls.append((url, params))
        return Response(self.event_payload if url.endswith("/fixtures/events") else self.fixture_payload)


def _candidate(fid=123, home="Home FC", away="Away FC", time="15:00", score=(1, 0), status="FT"):
    return {"fixture": {"id": fid, "date": f"2026-12-20T{time}:00+00:00", "status": {"short": status}},
            "teams": {"home": {"id": 10, "name": home}, "away": {"id": 20, "name": away}},
            "goals": {"home": score[0], "away": score[1]}}


def test_resolver_requires_one_exact_fixture_candidate():
    client = Client({"response": [_candidate()]})
    got = resolve_api_football_fixture(client, base_url="https://v3.football.api-sports.io",
        api_key="x", kickoff_utc="2026-12-20T15:00:00Z", home_name="Home FC",
        away_name="Away FC", final_score={"home": 1, "away": 0})
    assert got["status"] == "RESOLVED_UNIQUE" and got["candidate"]["fixture_id"] == 123
    assert len(got["lookup_payload_sha256"]) == 64


def test_resolver_rejects_ambiguous_candidates():
    client = Client({"response": [_candidate(123), _candidate(124)]})
    got = resolve_api_football_fixture(client, base_url="https://v3.football.api-sports.io",
        api_key="x", kickoff_utc="2026-12-20T15:00:00Z", home_name="Home FC",
        away_name="Away FC", final_score={"home": 1, "away": 0})
    assert got["status"] == "AMBIGUOUS_MATCH" and not got["release_to_engine"]


def test_resolver_rejects_wrong_venue_score_time_and_unfinished_status():
    client = Client({"response": [_candidate(home="Away FC", away="Home FC"),
        _candidate(score=(2, 0)), _candidate(time="18:00"), _candidate(status="NS")]})
    got = resolve_api_football_fixture(client, base_url="https://v3.football.api-sports.io",
        api_key="x", kickoff_utc="2026-12-20T15:00:00Z", home_name="Home FC",
        away_name="Away FC", final_score={"home": 1, "away": 0})
    assert got["status"] == "NO_MATCH"
    assert got["rejected_counts"]["team_identity"] == 1
    assert got["rejected_counts"]["score"] == 1


def test_resolver_rejects_naive_kickoff_and_bad_tolerance():
    client = Client({"response": []})
    with pytest.raises(FixtureResolutionError, match="timezone"):
        resolve_api_football_fixture(client, base_url="https://v3.football.api-sports.io",
            api_key="x", kickoff_utc="2026-12-20T15:00:00", home_name="Home FC",
            away_name="Away FC", final_score={"home": 1, "away": 0})
    with pytest.raises(FixtureResolutionError, match="tolerance"):
        resolve_api_football_fixture(client, base_url="https://v3.football.api-sports.io",
            api_key="x", kickoff_utc="2026-12-20T15:00:00Z", home_name="Home FC",
            away_name="Away FC", final_score={"home": 1, "away": 0}, kickoff_tolerance_minutes=31)


def test_end_to_end_crosschecks_independent_goal_feeds():
    client = Client({"response": [_candidate(score=(1, 1))]}, {"response": [
        {"time": {"elapsed": 31, "extra": None}, "team": {"id": 10}, "type": "Goal", "detail": "Normal Goal"},
        {"time": {"elapsed": 75, "extra": None}, "team": {"id": 20}, "type": "Goal", "detail": "Normal Goal"}]})
    oldb = {"match_id": 88, "kickoff": "2026-12-20T15:00:00Z", "finished": True,
        "home_team": {"id": 10, "name": "Home FC"}, "away_team": {"id": 20, "name": "Away FC"},
        "full_time_score": {"home": 1, "away": 1}, "goals": [
            {"scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 32, "scoringTeamId": 10},
            {"scoreTeam1": 1, "scoreTeam2": 1, "matchMinute": 75, "scoringTeamId": 20}]}
    result = crosscheck_openligadb_match(client, api_base_url="https://v3.football.api-sports.io",
        api_key="x", openligadb_match=oldb)
    assert result["status"] == "REAL_VALID_CROSSCHECKED"
    assert result["release_to_engine"] is True and result["events_complete"] is False
    assert result["comparison"]["goal_count"] == 2 and len(client.calls) == 2


def test_unresolved_fixture_never_fetches_second_goal_feed():
    client = Client({"response": [_candidate(score=(0, 0))]})
    result = crosscheck_openligadb_match(client, api_base_url="https://v3.football.api-sports.io",
        api_key="x", openligadb_match={"match_id": 88, "kickoff": "2026-12-20T15:00:00Z",
        "finished": True, "home_team": {"id": 10, "name": "Home FC"},
        "away_team": {"id": 20, "name": "Away FC"}, "full_time_score": {"home": 1, "away": 1},
        "goals": [
            {"scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 32, "scoringTeamId": 10},
            {"scoreTeam1": 1, "scoreTeam2": 1, "matchMinute": 75, "scoringTeamId": 20}]})
    assert result["status"] == "NO_MATCH" and not result["release_to_engine"]
    assert len(client.calls) == 1
