from contract58321_api_football_goal_adapter import (
    ApiFootballGoalAdapterError, fetch_api_football_goal_envelope,
)


class Response:
    def __init__(self, payload):
        import json
        self.content = json.dumps(payload).encode()
        self.payload = payload
    def raise_for_status(self):
        return None
    def json(self):
        return self.payload


class Client:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
    def get(self, url, headers=None, params=None):
        self.calls.append((url, headers, params))
        return Response(self.payload)


FIXTURE = {
    "kickoff_utc": "2026-12-20T15:00:00Z",
    "home_name": "Home FC", "away_name": "Away FC",
    "final_score": {"home": 1, "away": 1},
}


def test_api_football_adapter_returns_provenance_backed_goal_only_envelope():
    client = Client({"response": [
        {"time": {"elapsed": 33, "extra": None}, "team": {"id": 10},
         "type": "Goal", "detail": "Normal Goal", "player": {"name": "H"}},
        {"time": {"elapsed": 90, "extra": 2}, "team": {"id": 20},
         "type": "Goal", "detail": "Penalty", "player": {"name": "A"}},
        {"time": {"elapsed": 50, "extra": None}, "team": {"id": 20},
         "type": "Goal", "detail": "Missed Penalty", "player": {"name": "A"}},
    ]})
    got = fetch_api_football_goal_envelope(
        client, base_url="https://v3.football.api-sports.io",
        api_key="secret-test", fixture_id=987, fixture=FIXTURE,
        home_team_id=10, away_team_id=20,
    )
    assert got["provider"] == "API-Football"
    assert got["origin_id"] == "v3.football.api-sports.io"
    assert len(got["payload_sha256"]) == 64
    assert len(got["record_sha256"]) == 64
    assert [e["team_side"] for e in got["events"]] == ["home", "away"]
    assert got["events"][-1]["minute"] == 92
    assert got["events_complete"] is False
    assert client.calls[0][2] == {"fixture": 987}
    assert "secret-test" not in repr(got)


def test_api_football_adapter_rejects_goal_sequence_that_does_not_match_final_score():
    client = Client({"response": [
        {"time": {"elapsed": 33, "extra": None}, "team": {"id": 10},
         "type": "Goal", "detail": "Normal Goal"},
    ]})
    try:
        fetch_api_football_goal_envelope(
            client, base_url="https://v3.football.api-sports.io",
            api_key="secret-test", fixture_id=987, fixture=FIXTURE,
            home_team_id=10, away_team_id=20,
        )
    except ApiFootballGoalAdapterError as exc:
        assert "DOES_NOT_RECONCILE" in str(exc)
    else:
        raise AssertionError("unreconciled goal sequence must fail closed")


def test_api_football_adapter_rejects_unknown_goal_team():
    client = Client({"response": [
        {"time": {"elapsed": 33, "extra": None}, "team": {"id": 999},
         "type": "Goal", "detail": "Normal Goal"},
        {"time": {"elapsed": 90, "extra": None}, "team": {"id": 20},
         "type": "Goal", "detail": "Normal Goal"},
    ]})
    try:
        fetch_api_football_goal_envelope(
            client, base_url="https://v3.football.api-sports.io",
            api_key="secret-test", fixture_id=987, fixture=FIXTURE,
            home_team_id=10, away_team_id=20,
        )
    except ApiFootballGoalAdapterError as exc:
        assert "TEAM_ID_NOT_IN_FIXTURE" in str(exc)
    else:
        raise AssertionError("unknown team identity must fail closed")
