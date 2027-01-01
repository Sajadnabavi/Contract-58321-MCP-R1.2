import json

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
                home_id, away_id = (10, 30+i) if team == 10 else (30+i, 20)
                rows.append({
                    "fixture": {"id": team*100+i, "date": f"2026-12-{i+1:02d}T18:00:00+00:00",
                                "status": {"short": "FT"}},
                    "teams": {"home": {"id": home_id}, "away": {"id": away_id}},
                    "goals": {"home": 1, "away": 0},
                    "score": {"fulltime": {"home": 1, "away": 0}},
                })
            return FakeResponse({"response": rows, "errors": []})
        fid = int(params["fixture"])
        idx = fid % 100
        home_id, away_id = (10, 30+idx) if fid // 100 == 10 else (30+idx, 20)
        if endpoint == "statistics":
            return FakeResponse({"response": [
                {"team": {"id": home_id}, "statistics": [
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
                {"time": {"elapsed": 30, "extra": None}, "team": {"id": home_id},
                 "type": "Goal", "detail": "Normal Goal"},
            ], "errors": []})
        if endpoint == "lineups":
            return FakeResponse({"response": [
                {"team": {"id": home_id, "name": "Home"}, "coach": {"id": 1, "name": "Coach H"},
                 "formation": "4-3-3", "startXI": [], "substitutes": []},
                {"team": {"id": away_id, "name": "Away"}, "coach": {"id": 2, "name": "Coach A"},
                 "formation": "4-2-3-1", "startXI": [], "substitutes": []},
            ], "errors": []})
        if endpoint == "players":
            return FakeResponse({"response": [
                {"team": {"id": home_id}, "players": [
                    {"player": {"id": 501, "name": "Forward"},
                     "statistics": [{"games": {"minutes": 90, "position": "F", "rating": "7.4",
                                                   "captain": False, "substitute": False},
                                     "shots": {"total": 3, "on": 2},
                                     "goals": {"total": 1, "assists": 0}}]}
                ]},
                {"team": {"id": away_id}, "players": []},
            ], "errors": []})
        raise AssertionError(endpoint)


def test_missing_api_key_keeps_all_windows_unknown(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    result = acquisition.acquire_professional_evidence(
        fixture={"fixture_id": "f", "kickoff_utc": "2026-12-28T20:00:00Z",
                 "home_team_id": 10, "away_team_id": 20}
    )
    assert result["status"] == "NO_VERIFIED_HISTORY"
    assert result["api_football_requests_made"] == 0
    assert result["release_eligible"] is False
    assert result["features"]["windows"]["run1_home_all_venue"]["status"] == "UNKNOWN_NO_VERIFIED_MATCHES"


def test_four_independent_windows_normalize_to_evidence_brain(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-only")
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    result = acquisition.acquire_professional_evidence(
        fixture={"fixture_id": "f", "kickoff_utc": "2026-12-28T20:00:00Z",
                 "home_team_id": 10, "away_team_id": 20}
    )
    assert result["status"] == "EXECUTED"
    assert result["features"]["cutoff_utc"] == "2026-12-28T19:50:00+00:00"
    assert all(v["sample_count"] == 5 for v in result["features"]["windows"].values())
    assert len(set(result["run_independence"]["acquisition_ids"].values())) == 4
    assert result["run_independence"]["run2l_not_derived_from_run1"] is True
    assert result["api_football_requests_made"] == 84
    assert result["api_football_request_cost_status"] == "HIGH_COST_NEAR_FREE_DAILY_LIMIT"
    assert result["features"]["consumer_contract"]["four_engine_numeric_consumption"] == "NOT_EXECUTED"
    assert result["windows"]["run1_home_all_venue"]["matches"][0]["player_stats"][0]["minutes"] == 90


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


def test_extra_time_fixture_is_excluded_from_90_minute_history():
    row = {
        "fixture": {"id": 9, "date": "2026-12-01T18:00:00Z", "status": {"short": "AET"}},
        "teams": {"home": {"id": 10}, "away": {"id": 20}},
        "goals": {"home": 2, "away": 1},
        "score": {"fulltime": {"home": 1, "away": 1}},
    }
    assert acquisition._fixture_identity(row) is None


def test_provider_history_failure_is_isolated(monkeypatch):
    class BrokenClient(FakeClient):
        def get(self, url, headers=None, params=None):
            if url.endswith("/fixtures"):
                raise acquisition.httpx.ConnectError("offline")
            return super().get(url, headers=headers, params=params)
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-only")
    monkeypatch.setattr(acquisition.httpx, "Client", BrokenClient)
    result = acquisition.acquire_professional_evidence(
        fixture={"fixture_id": "f", "kickoff_utc": "2026-12-28T20:00:00Z",
                 "home_team_id": 10, "away_team_id": 20}
    )
    assert result["status"] == "NO_VERIFIED_HISTORY"
    assert all(v["sample_count"] == 0 for v in result["windows"].values())


def test_openligadb_fallback_performs_two_fresh_run_snapshots(monkeypatch):
    calls = {"count": 0}
    matches = []
    for i in range(5):
        matches.append({
            "match_id": 100+i, "kickoff": f"2026-12-{i+1:02d}T18:00:00Z",
            "finished": True,
            "home_team": {"id": 10, "name": "Home FC"},
            "away_team": {"id": 30+i, "name": f"Opponent H{i}"},
            "full_time_score": {"home": 1, "away": 0},
            "goals": [{"scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 45,
                       "scoringTeamId": 10, "goalGetterID": 501, "goalGetterName": "Home Scorer",
                       "isPenalty": False, "isOwnGoal": False}],
        })
    for i in range(5):
        matches.append({
            "match_id": 200+i, "kickoff": f"2026-12-{i+6:02d}T18:00:00Z",
            "finished": True,
            "home_team": {"id": 40+i, "name": f"Opponent A{i}"},
            "away_team": {"id": 20, "name": "Away FC"},
            "full_time_score": {"home": 0, "away": 1},
            "goals": [{"scoreTeam1": 0, "scoreTeam2": 1, "matchMinute": 65,
                       "scoringTeamId": 20, "goalGetterID": 502, "goalGetterName": "Away Scorer",
                       "isPenalty": False, "isOwnGoal": False}],
        })

    def fake_fetch(league, season):
        calls["count"] += 1
        return {
            "provider": "OpenLigaDB", "source_url": f"https://example.org/{league}/{season}",
            "retrieved_at_utc": f"2026-12-28T19:0{calls['count']}:00+00:00",
            "license": "ODbL", "matches": matches,
        }

    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.setattr(acquisition, "fetch_league_matches", fake_fetch)
    result = acquisition.acquire_professional_evidence(
        fixture={
            "fixture_id": "openliga-fallback", "kickoff_utc": "2026-12-28T20:00:00Z",
            "home_team_name": "Home FC", "away_team_name": "Away FC",
            "league_shortcut": "BL1", "season": 2026,
        }
    )
    assert result["status"] == "EXECUTED"
    assert calls["count"] == 2
    assert result["run_independence"]["fallback_run_snapshots_separate"] is True
    assert result["league_context"]["rows_used"] == 10
    assert result["features"]["league_rows_used"] == 10
    assert all(result["windows"][key]["sample_count"] == 5 for key in (
        "run1_home_all_venue", "run1_away_all_venue",
        "run2l_home_home", "run2l_away_away",
    ))
    compiled_home = result["features"]["windows"]["run1_home_all_venue"]["matches"][0]
    assert compiled_home["score_state"]["status"].startswith("UNKNOWN")
    assert compiled_home["goal_sequence_complete"] is True
    assert compiled_home["goal_events"][0]["score_home"] == 1
    assert compiled_home["goal_sequence_recovery"]["status"] == "REAL_VALID_NOT_CROSSCHECKED"
    home_row = result["windows"]["run1_home_all_venue"]["matches"][0]
    assert home_row["goal_sequence_complete"] is True
    assert home_row["events_complete"] is False
    assert home_row["detail_status"]["events"] == "UNKNOWN_NOT_IN_OPENLIGADB_GOAL_ONLY_NOT_FULL_TIMELINE"
    assert home_row["detail_status"]["goal_events"] == "GOAL_SEQUENCE_COMPLETE"
    assert home_row["goal_sequence_recovery"]["status"] == "REAL_VALID_NOT_CROSSCHECKED"
    assert home_row["goal_sequence_recovery"]["release_to_engine"] is False
    assert home_row["goal_sequence_recovery"]["valid_source_ids"]
    ledger = result["windows"]["run1_home_all_venue"]["source_ledger"]
    goal_ledger = next(item for item in ledger if item.get("feature") == "goal_events")
    assert goal_ledger["source_id"] == home_row["goal_events_source_id"]
    assert home_row["goal_sequence_recovery"]["attempts"][0]["payload_sha256"] == goal_ledger["payload_sha256"]
    assert result["fallback"]["runs"]["RUN1"]["payload_hash_kind"] == "NORMALIZED_PROVIDER_OBJECT_SHA256"
    assert len(result["fallback"]["runs"]["RUN1"]["payload_sha256"]) == 64


def test_missed_penalty_does_not_increment_verified_score():
    payload = {"response": [
        {"time": {"elapsed": 40, "extra": None}, "team": {"id": 10},
         "type": "Goal", "detail": "Missed Penalty"},
    ]}
    events, complete = acquisition._event_timeline(payload, 10, 20, 0, 0)
    assert complete is True
    assert events[0]["type"] == "non_goal_attempt"
    assert events[0]["score_home"] == 0


def test_rate_limit_opens_circuit_and_stops_additional_provider_calls():
    class RateLimitResponse:
        status_code = 429
        def raise_for_status(self):
            request = acquisition.httpx.Request("GET", "https://provider.test/fixtures")
            response = acquisition.httpx.Response(429, request=request)
            raise acquisition.httpx.HTTPStatusError("rate limited", request=request, response=response)
    class Inner:
        def __init__(self):
            self.calls = 0
        def get(self, *args, **kwargs):
            self.calls += 1
            return RateLimitResponse()
    inner = Inner()
    client = acquisition._RateLimitClient(inner)
    try:
        client.get("https://provider.test/fixtures")
    except acquisition.httpx.HTTPStatusError:
        pass
    assert client.rate_limited is True
    try:
        client.get("https://provider.test/fixtures")
        assert False, "circuit should prevent a second outbound request"
    except acquisition.AcquisitionError as exc:
        assert "CIRCUIT_OPEN" in str(exc)
    assert inner.calls == 1


def test_captured_openligadb_dataset_runs_real_four_window_pipeline(monkeypatch):
    from pathlib import Path
    snapshot_path = Path(__file__).parent / "data" / "openligadb" / "bl1-2026.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    retrievals = {"count": 0}

    def captured_snapshot(league, season):
        retrievals["count"] += 1
        copied = dict(snapshot)
        copied["retrieved_at_utc"] = f"2026-12-28T20:30:{retrievals['count']:02d}+00:00"
        return copied

    monkeypatch.setenv("API_FOOTBALL_KEY", "")
    monkeypatch.setattr(acquisition, "fetch_league_matches", captured_snapshot)
    result = acquisition.acquire_professional_evidence(
        fixture={
            "fixture_id": "openligadb-real-snapshot-83282",
            "kickoff_utc": "2027-01-08T19:30:00Z",
            "home_team_name": "Borussia Dortmund",
            "away_team_name": "1. FSV Mainz 05",
            "league_shortcut": "bl1", "season": 2026,
        }
    )
    assert result["status"] == "EXECUTED"
    assert retrievals["count"] == 2
    assert result["run_independence"]["fallback_run_snapshots_separate"] is True
    assert all(result["windows"][key]["sample_count"] == 5 for key in (
        "run1_home_all_venue", "run1_away_all_venue",
        "run2l_home_home", "run2l_away_away",
    ))
    assert result["league_context"]["rows_used"] == 126
    assert result["features"]["windows"]["run1_home_all_venue"]["matches"][0]["source_id"].startswith(
        "openligadb:bl1:2026:match:"
    )
    assert result["features"]["windows"]["run1_home_all_venue"]["matches"][0]["score_state"]["status"].startswith(
        "UNKNOWN"
    )


def test_cached_openligadb_replay_is_not_mislabeled_as_independent_run2l(monkeypatch):
    from pathlib import Path
    snapshot_path = Path(__file__).parent / "data" / "openligadb" / "bl1-2026.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))

    def unavailable_live_source(league, season):
        raise acquisition.httpx.ConnectError("OpenLigaDB offline")

    monkeypatch.setenv("API_FOOTBALL_KEY", "")
    monkeypatch.setattr(acquisition, "fetch_league_matches", unavailable_live_source)
    result = acquisition.acquire_professional_evidence(
        fixture={
            "fixture_id": "cached-openliga-83282",
            "kickoff_utc": "2027-01-08T19:30:00Z",
            "home_team_name": "Borussia Dortmund",
            "away_team_name": "1. FSV Mainz 05",
            "league_shortcut": "bl1", "season": 2026,
        }
    )
    assert result["status"] == "EXECUTED_PARTIAL", result.get("fallback")
    assert result["fallback"]["status"] == "EXECUTED_CACHED_NOT_INDEPENDENT"
    assert result["run_independence"]["cached_snapshot_replay_used"] is True
    assert result["run_independence"]["fallback_run_snapshots_separate"] is False
    assert result["run_independence"]["run2l_not_derived_from_run1"] is False
    assert all(result["windows"][key]["sample_count"] == 5 for key in (
        "run1_home_all_venue", "run1_away_all_venue",
        "run2l_home_home", "run2l_away_away",
    ))


def test_openligadb_run_uses_kickoff_minus_ten_cutoff(monkeypatch):
    captured = {}
    snapshot = {
        "provider": "OpenLigaDB", "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": "2026-12-28T17:00:00+00:00",
        "league_shortcut": "bl1", "season": 2026, "matches": [],
    }
    monkeypatch.setattr(acquisition, "_fetch_openligadb_snapshot",
                        lambda league, season: snapshot)
    monkeypatch.setattr(acquisition, "resolve_team_names", lambda snap, home, away: {
        "home_team": {"id": 10, "name": home},
        "away_team": {"id": 20, "name": away},
    })

    def fake_team_form(snap, team_id, kickoff_utc):
        captured[team_id] = kickoff_utc
        return {"all_recent": [], "home_recent": [], "away_recent": []}

    monkeypatch.setattr(acquisition, "team_form", fake_team_form)
    acquisition._openligadb_run(fixture={
        "kickoff_utc": "2026-12-28T20:00:00+02:00",
        "home_team_name": "Home FC", "away_team_name": "Away FC",
        "league_shortcut": "bl1", "season": 2026,
    }, run_label="RUN1")
    assert captured == {
        10: "2026-12-28T17:50:00+00:00",
        20: "2026-12-28T17:50:00+00:00",
    }


def test_amd337_single_run_adapter_never_prefetches_run2l_during_run1(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-only")
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    result = acquisition.acquire_professional_evidence_run(
        fixture={"fixture_id": "amd337", "kickoff_utc": "2026-12-26T17:30:00Z",
                 "home_team_id": 10, "away_team_id": 20},
        run_label="RUN1",
    )
    assert result["run_label"] == "RUN1"
    assert set(result["windows"]) == {"run1_home_all_venue", "run1_away_all_venue"}
    assert result["sample_counts"] == {"run1_home_all_venue": 5, "run1_away_all_venue": 5}
    assert result["api_football_requests_made"] == 42
    assert result["four_engine_execution"] == "NOT_EXECUTED_BY_ACQUISITION_ADAPTER"
    assert result["prediction_release_eligible"] is False


def test_amd337_run2l_adapter_fetches_only_venue_specific_windows(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-only")
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    result = acquisition.acquire_professional_evidence_run(
        fixture={"fixture_id": "amd337", "kickoff_utc": "2026-12-26T17:30:00Z",
                 "home_team_id": 10, "away_team_id": 20},
        run_label="RUN2L",
    )
    assert result["run_label"] == "RUN2L"
    assert set(result["windows"]) == {"run2l_home_home", "run2l_away_away"}
    assert result["sample_counts"] == {"run2l_home_home": 5, "run2l_away_away": 5}
    assert result["api_football_requests_made"] == 42
    assert "only after" in result["sequence_contract"]


def test_amd337_rejects_unknown_run_label_before_provider_calls(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-only")
    with __import__("pytest").raises(acquisition.AcquisitionError, match="RUN1 or RUN2L"):
        acquisition.acquire_professional_evidence_run(
            fixture={"kickoff_utc": "2026-12-26T17:30:00Z",
                     "home_team_id": 10, "away_team_id": 20},
            run_label="BOTH",
        )
