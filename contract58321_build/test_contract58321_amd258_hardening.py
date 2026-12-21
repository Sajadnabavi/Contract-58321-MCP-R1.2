from datetime import datetime, timezone, timedelta
from unittest.mock import patch

import pytest

import contract58321_football_data_adapter as adapter
import contract58321_amd257_pipeline as pipeline


def test_football_data_adapter_checks_completion_time_not_request_start():
    kickoff = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    cutoff = datetime.fromisoformat(kickoff) - timedelta(minutes=10)
    class Clock(datetime):
        current = cutoff - timedelta(seconds=1)
        @classmethod
        def now(cls, tz=None):
            value = cls.current
            return value if tz is None else value.astimezone(tz)

    def slow_response(*args, **kwargs):
        Clock.current = cutoff + timedelta(seconds=1)
        return {"matches": []}

    with patch.object(adapter, "datetime", Clock), \
         patch.object(adapter, "_get", side_effect=slow_response), \
         patch.dict("os.environ", {}, clear=True):
        with pytest.raises(adapter.ProviderError, match="completed acquisition"):
            adapter.fetch_team_matches(57, kickoff, token="test-token")


def test_names_mode_rejects_kickoff_not_matching_exact_fixture():
    snapshot = {
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": "2026-12-21T10:00:00+00:00",
        "matches": [{
            "match_id": 123,
            "kickoff": "2026-12-21T18:30:00Z",
            "league": "Bundesliga",
            "timezone_id": "W. Europe Standard Time",
            "home_team": {"id": 10, "name": "Home FC"},
            "away_team": {"id": 20, "name": "Away FC"},
        }],
    }
    with patch.object(pipeline, "fetch_league_matches", return_value=snapshot):
        with pytest.raises(adapter.ProviderError, match="does not uniquely match"):
            pipeline.run_pipeline_by_names(
                "Home FC", "Away FC", "bl1", 2026,
                kickoff_utc="2026-12-21T19:30:00Z", mc_samples=100,
            )


def test_names_mode_accepts_only_exact_pairing_and_kickoff(monkeypatch):
    snapshot = {
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": "2026-12-21T10:00:00+00:00",
        "matches": [{
            "match_id": 123,
            "kickoff": "2026-12-21T18:30:00Z",
            "league": "Bundesliga",
            "timezone_id": "W. Europe Standard Time",
            "home_team": {"id": 10, "name": "Home FC"},
            "away_team": {"id": 20, "name": "Away FC"},
        }],
    }
    monkeypatch.setattr(pipeline, "fetch_league_matches", lambda *a, **k: snapshot)
    monkeypatch.setattr(pipeline, "run_pipeline", lambda *a, **k: {
        "fixture": {"home_team_id": 10, "away_team_id": 20},
        "status": "EXECUTED_ESTIMATED_RESULTS_ONLY",
    })
    got = pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2026-12-21T18:30:00Z", mc_samples=100,
    )
    assert got["fixture"]["provider_match_id"] == 123
    assert got["fixture"]["provider_league"] == "Bundesliga"
