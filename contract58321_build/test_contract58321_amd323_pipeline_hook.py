from contract58321_build import contract58321_amd257_pipeline as pipeline


def _snapshot():
    return {
        "season": 2026,
        "retrieved_at_utc": "2026-12-29T18:00:00+00:00",
        "source_url": "https://example.invalid/openligadb",
        "matches": [{
            "match_id": 123,
            "kickoff": "2027-01-05T20:00:00Z",
            "finished": False,
            "home_team": {"id": 1, "name": "Home FC"},
            "away_team": {"id": 2, "name": "Away FC"},
            "league": "Bundesliga",
            "timezone_id": "Europe/Berlin",
        }],
    }


def _patch_named_fixture_path(monkeypatch):
    monkeypatch.setattr(pipeline, "fetch_league_matches", lambda *_: _snapshot())
    monkeypatch.setattr(pipeline, "resolve_team_names", lambda *_: {
        "home_team": {"id": 1, "name": "Home FC"},
        "away_team": {"id": 2, "name": "Away FC"},
    })
    monkeypatch.setattr(pipeline, "run_pipeline", lambda *args, **kwargs: {
        "status": "EXECUTED_PARTIAL_RESULTS_ONLY", "fixture": {},
        "forecast_classes": {"run1_selected_class": "1"},
    })


def test_amd305_and_amd324_are_invoked_and_attached_to_named_prediction(monkeypatch):
    _patch_named_fixture_path(monkeypatch)
    monkeypatch.setenv("AMD305_COMPETITION_NAME", "1. Bundesliga")
    calls = []
    amd324_calls = []
    def collect_open_matchday(**kwargs):
        amd324_calls.append(kwargs)
        return {"status": "EXECUTED_PARTIAL", "independence_audit": {
            "separate_catalogue_requests": True, "separate_results_csv_requests": True}}
    monkeypatch.setattr(pipeline, "collect_open_matchday_independent_runs", collect_open_matchday)

    def collect(**kwargs):
        calls.append(kwargs)
        return {
            "status": "EXECUTED_PARTIAL",
            "run1": {"run_id": "RUN1"},
            "run2l": {"run_id": "RUN2L"},
            "consumer_status": {"four_engine_numeric_consumption": "NOT_EXECUTED_AMD306_REQUIRED"},
        }

    monkeypatch.setattr(pipeline, "collect_historical_xg_windows", collect)
    result = pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2027-01-05T20:00:00Z", mc_samples=100,
    )

    assert len(calls) == 1
    assert calls[0]["home_team_name"] == "Home FC"
    assert calls[0]["away_team_name"] == "Away FC"
    assert calls[0]["competition_name"] == "1. Bundesliga"
    assert calls[0]["season_name"] == "2026"
    assert result["amd305_historical_xg"]["status"] == "EXECUTED_PARTIAL"
    assert result["amd305_historical_xg"]["forecast_effect"] == "NONE_DIAGNOSTIC_ONLY"
    assert len(amd324_calls) == 1
    assert amd324_calls[0]["competition_name"] == "Bundesliga"
    assert amd324_calls[0]["season_start_year"] == 2026
    assert amd324_calls[0]["home_team"] == "Home FC"
    assert amd324_calls[0]["away_team"] == "Away FC"
    assert result["amd324_open_matchday"]["status"] == "EXECUTED_PARTIAL"
    assert result["amd324_open_matchday"]["forecast_effect"] == "NONE_DIAGNOSTIC_ONLY"
    assert result["forecast_classes"]["run1_selected_class"] == "1"


def test_amd305_failure_does_not_stop_named_prediction(monkeypatch):
    _patch_named_fixture_path(monkeypatch)
    monkeypatch.setattr(pipeline, "collect_open_matchday_independent_runs",
                        lambda **_kwargs: {"status": "EXECUTED_PARTIAL"})

    def fail(**_kwargs):
        raise TimeoutError("StatsBomb source timed out")

    monkeypatch.setattr(pipeline, "collect_historical_xg_windows", fail)
    result = pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2027-01-05T20:00:00Z", mc_samples=100,
    )

    assert result["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
    assert result["amd305_historical_xg"]["status"] == "SOURCE_OR_COLLECTOR_FAILURE"
    assert result["amd305_historical_xg"]["forecast_effect"] == "NONE_DIAGNOSTIC_ONLY"
    assert result["forecast_classes"]["run1_selected_class"] == "1"



def test_amd324_source_failure_does_not_stop_named_prediction(monkeypatch):
    _patch_named_fixture_path(monkeypatch)
    monkeypatch.setattr(pipeline, "collect_historical_xg_windows",
                        lambda **_kwargs: {"status": "EXECUTED_PARTIAL"})
    def fail(**_kwargs):
        raise TimeoutError("Open-Matchday source timed out")
    monkeypatch.setattr(pipeline, "collect_open_matchday_independent_runs", fail)
    result = pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2027-01-05T20:00:00Z", mc_samples=100,
    )
    assert result["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
    assert result["amd324_open_matchday"]["status"] == "SOURCE_OR_COLLECTOR_FAILURE"
    assert result["amd324_open_matchday"]["forecast_effect"] == "NONE_DIAGNOSTIC_ONLY"
    assert result["forecast_classes"]["run1_selected_class"] == "1"



def test_amd305_window_override_is_bounded_and_passed_to_collector(monkeypatch):
    _patch_named_fixture_path(monkeypatch)
    monkeypatch.setenv("AMD305_MAX_MATCHES", "5")
    calls = []
    monkeypatch.setattr(pipeline, "collect_historical_xg_windows",
                        lambda **kwargs: calls.append(kwargs) or {"status": "EXECUTED_PARTIAL"})
    monkeypatch.setattr(pipeline, "collect_open_matchday_independent_runs",
                        lambda **kwargs: {"status": "EXECUTED_PARTIAL"})
    pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2027-01-05T20:00:00Z", mc_samples=100,
    )
    assert calls[0]["max_matches"] == 5
