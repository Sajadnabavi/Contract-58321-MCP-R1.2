import json
from datetime import datetime, timezone

import contract58321_evidence_acquisition as acquisition


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.content = json.dumps(payload).encode()
    def raise_for_status(self):
        return None
    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, *args, **kwargs):
        self.calls = []
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def get(self, url, headers=None, params=None):
        endpoint = url.rsplit("/", 1)[-1]
        params = params or {}
        self.calls.append((endpoint, params))
        if endpoint == "fixtures":
            team = int(params["team"])
            rows = []
            for i in range(5):
                is_home = team == 10
                home_id, away_id = (10, 30+i) if is_home else (30+i, 20)
                rows.append({
                    "fixture": {"id": team*100+i, "date": f"2026-12-{i+1:02d}T18:00:00+00:00",
                                "status": {"short": "FT"}},
                    "teams": {"home": {"id": home_id}, "away": {"id": away_id}},
                    "goals": {"home": 1, "away": 0},
                })
            return FakeResponse({"response": rows, "errors": []})
        fid = int(params["fixture"])
        if endpoint == "statistics":
            return FakeResponse({"response": [
                {"team": {"id": 10}, "statistics": [
                    {"type": "Total Shots", "value": 12},
                    {"type": "Shots on Goal", "value": 5},
                    {"type": "Ball Possession", "value": "55%"},
                ]},
                {"team": {"id": away_id}, "statistics": [
                    {"type": "Total Shots", "value": 7},
                    {"type": "Shots on Goal", "value": 2},
                    {"type": "Ball Possession", "value": "45%"},
                ]},
            ], "errors": []})
        if endpoint == "events":
            return FakeResponse({"response": [
                {"time": {"elapsed": 30, "extra": None}, "team": {"id": 10},
                 "type": "Goal", "detail": "Normal Goal"},
            ], "errors": []})
        if endpoint == "lineups":
            return FakeResponse({"response": [
                {"team": {"id": 10 if fid // 100 == 10 else 30+(fid % 100), "name": "Home"}, "coach": {"id": 1, "name": "Coach H"},
                 "formation": "4-3-3", "startXI": [], "substitutes": []},
                {"team": {"id": 30+(fid % 100) if fid // 100 == 10 else 20, "name": "Away"}, "coach": {"id": 2, "name": "Coach A"},
                 "formation": "4-2-3-1", "startXI": [], "substitutes": []},
            ], "errors": []})
        raise AssertionError(endpoint)


def test_missing_api_key_keeps_all_windows_unknown(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    result = acquisition.acquire_professional_evidence(
        fixture={"fixture_id": "f", "kickoff_utc": "2026-12-28T20:00:00Z",
                 "home_team_id": 10, "away_team_id": 20}
    )
    assert result["status"] == "NOT_CONNECTED_KEY_REQUIRED"
    assert all(v["status"] == "UNKNOWN_NO_PROVIDER_CREDENTIAL"
               for v in result["windows"].values())


def test_four_independent_windows_normalize_to_evidence_brain(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-only")
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    result = acquisition.acquire_professional_evidence(
        fixture={"fixture_id": "f", "kickoff_utc": "2026-12-28T20:00:00Z",
                 "home_team_id": 10, "away_team_id": 20}
    )
    assert result["status"] == "EXECUTED"
    assert all(v["sample_count"] == 5 for v in result["features"]["windows"].values())
    assert len(set(result["run_independence"]["acquisition_ids"].values())) == 4
    assert result["run_independence"]["run2l_not_derived_from_run1"] is True
    assert result["features"]["consumer_contract"]["four_engine_numeric_consumption"] == "NOT_EXECUTED"


def test_event_timeline_requires_goal_score_reconciliation():
    payload = {"response": [
        {"time": {"elapsed": 20, "extra": None}, "team": {"id": 10},
         "type": "Goal", "detail": "Normal Goal"},
    ]}
    events, complete = acquisition._event_timeline(payload, 10, 20, 1, 0)
    assert complete is True
    assert events[-1]["score_home"] == 1
    assert acquisition._event_timeline(payload, 10, 20, 2, 0)[1] is False


def test_stats_normalizer_preserves_missing_fields_as_missing():
    payload = {"response": [
        {"team": {"id": 10}, "statistics": [
            {"type": "Total Shots", "value": 10},
            {"type": "Ball Possession", "value": "52%"},
        ]},
        {"team": {"id": 20}, "statistics": []},
    ]}
    own, opponent = acquisition._team_stats(payload, 10)
    assert own["shots"] == 10
    assert own["possession_pct"] == 52
    assert "xg" not in own
    assert opponent == {}
