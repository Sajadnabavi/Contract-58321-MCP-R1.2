from datetime import datetime, timezone, timedelta

import contract58321_football_data_live as live
from contract58321_football_data_adapter import ProviderError


KICKOFF = "2027-01-05T20:00:00Z"


def _fixture_payload(home="Everton FC", away="Manchester City FC", kickoff=KICKOFF):
    return {"matches": [{
        "id": 9001, "utcDate": kickoff, "status": "SCHEDULED",
        "homeTeam": {"id": 62, "name": home},
        "awayTeam": {"id": 65, "name": away},
        "competition": {"id": 2021, "name": "Premier League"},
    }]}


def _team_result(team_id, venue, call_number):
    rows = []
    for i in range(5):
        rows.append({
            "match_id": f"{team_id}-{call_number}-{i}",
            "date": f"2026-12-{20-i:02d}T18:00:00+00:00",
            "team_id": str(team_id), "venue": venue,
            "result": "W" if i % 2 == 0 else "D",
            "goals_for": 2 if i % 2 == 0 else 1,
            "goals_against": 1, "duration": "REGULAR",
            "source_id": f"team-{team_id}-{call_number}",
        })
    source = {
        "source_id": f"team-{team_id}-{call_number}",
        "url": f"https://api.football-data.org/v4/teams/{team_id}/matches",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "payload_sha256": f"hash-{team_id}-{call_number}",
        "provider": "football-data.org v4",
    }
    return {
        "source": source, "all_recent": rows,
        "home_recent": rows if venue == "home" else [],
        "away_recent": rows if venue == "away" else [],
        "rejected_rows": {},
    }


def test_four_independent_windows_and_t10_lineage(monkeypatch):
    fixture_retrieved = datetime.now(timezone.utc)
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_args, **_kwargs: (_fixture_payload(), fixture_retrieved))
    calls = []

    def fetch(team_id, kickoff, token=None):
        calls.append((team_id, kickoff, token))
        number = len(calls)
        return _team_result(team_id, "home" if team_id == 62 else "away", number)

    monkeypatch.setattr(live, "fetch_team_matches", fetch)
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton", away_team_name="Manchester City",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token",
    )

    assert result["status"] == "EXECUTED"
    assert len(calls) == 4
    assert [x[0] for x in calls] == [62, 65, 62, 65]
    assert result["sample_quality"]["actual_counts"] == {
        "RUN1_HOME_ALL_VENUE": 5, "RUN1_AWAY_ALL_VENUE": 5,
        "RUN2L_HOME_HOME_ONLY": 5, "RUN2L_AWAY_AWAY_ONLY": 5,
    }
    assert result["independence_audit"]["four_independent_team_requests"] is True
    assert result["independence_audit"]["distinct_acquisition_ids"] is True
    assert result["independence_audit"]["windows_blended"] is False
    assert result["fixture"]["t10_cutoff_utc"] == "2027-01-05T19:50:00+00:00"
    assert result["fixture"]["stadium_local_timezone_status"] == "UNKNOWN_NOT_PROVEN_BY_CURRENT_FIXTURE_SOURCE"
    assert result["t10_gate"]["overall_t10_acceptance"] == "UTC_CUTOFF_ONLY_NOT_FULL_STADIUM_LOCAL_T10_ACCEPTANCE"
    assert result["run1"]["home_all_venue"][0]["available_at_utc"] is None
    assert result["xg_training_status"] == "BLOCKED_RESULT_PUBLICATION_TIME_UNKNOWN"
    assert result["forecast_effect"] == "NONE_DIAGNOSTIC_ONLY"


def test_missing_token_does_not_attempt_network(monkeypatch):
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("network called")))
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton", away_team_name="Manchester City",
        league_shortcut="pl", season_start_year=2026, kickoff_utc=KICKOFF,
    )
    assert result["status"] == "NOT_CONFIGURED"


def test_post_t10_blocks_before_any_request(monkeypatch):
    called = []
    monkeypatch.setattr(live, "_provider_get", lambda *a, **k: called.append(1))
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton", away_team_name="Manchester City",
        league_shortcut="pl", season_start_year=2026, kickoff_utc=past,
        token="test-token",
    )
    assert result["status"] == "BLOCKED_POST_T10"
    assert called == []


def test_fixture_lookup_is_exact_and_rejects_wrong_kickoff(monkeypatch):
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_args, **_kwargs: (_fixture_payload(kickoff="2027-01-05T21:00:00Z"),
                                                   datetime.now(timezone.utc)))
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton FC", away_team_name="Manchester City FC",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token",
    )
    assert result["status"] == "FIXTURE_NOT_FOUND"
    assert result["fixture_candidate_count"] == 0


def test_fixture_schedule_completed_after_t10_is_rejected(monkeypatch):
    kickoff = datetime.now(timezone.utc) + timedelta(minutes=15)
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_args, **_kwargs: (
                            _fixture_payload(kickoff=kickoff.isoformat()),
                            kickoff - timedelta(minutes=9),
                        ))
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton FC", away_team_name="Manchester City FC",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=kickoff.isoformat(), token="test-token",
    )
    assert result["status"] == "BLOCKED_POST_T10"


def test_one_window_failure_does_not_suppress_other_requests(monkeypatch):
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_args, **_kwargs: (_fixture_payload(), datetime.now(timezone.utc)))
    calls = []

    def fetch(team_id, kickoff, token=None):
        calls.append(team_id)
        if len(calls) == 1:
            raise ProviderError("temporary source outage")
        return _team_result(team_id, "home" if team_id == 62 else "away", len(calls))

    monkeypatch.setattr(live, "fetch_team_matches", fetch)
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton FC", away_team_name="Manchester City FC",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token",
    )
    assert calls == [62, 65, 62, 65]
    assert result["status"] == "EXECUTED_PARTIAL"
    assert result["sample_quality"]["actual_counts"]["RUN1_HOME_ALL_VENUE"] == 0
    assert result["sample_quality"]["actual_counts"]["RUN2L_AWAY_AWAY_ONLY"] == 5
    assert result["independence_audit"]["four_independent_team_requests"] is True


def test_rate_limit_retry_is_bounded_and_respects_t10(monkeypatch):
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_args, **_kwargs: (_fixture_payload(), datetime.now(timezone.utc)))
    calls = []
    sleeps = []

    def fetch(team_id, kickoff, token=None):
        calls.append(team_id)
        if len(calls) == 1:
            raise ProviderError("rate limited", retry_after_seconds=1)
        return _team_result(team_id, "home" if team_id == 62 else "away", len(calls))

    monkeypatch.setattr(live, "fetch_team_matches", fetch)
    monkeypatch.setattr(live.time, "sleep", lambda seconds: sleeps.append(seconds))
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton FC", away_team_name="Manchester City FC",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token", max_attempts=2,
    )
    assert sleeps == [1]
    assert calls == [62, 62, 65, 62, 65]
    assert result["status"] == "EXECUTED"


def test_unsupported_competition_and_invalid_inputs_fail_closed():
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton", away_team_name="Manchester City",
        league_shortcut="unknown", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token",
    )
    assert result["status"] == "UNSUPPORTED_COMPETITION_MAPPING"
    try:
        live.collect_football_data_independent_windows(
            home_team_name="Everton", away_team_name="Everton FC",
            league_shortcut="pl", season_start_year=2026,
            kickoff_utc=KICKOFF, token="test-token",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("identical normalized team identities must be rejected")
