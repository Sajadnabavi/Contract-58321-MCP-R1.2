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


def test_amd325_runs_after_amd324_and_is_attached_without_changing_pick(monkeypatch):
    _patch_named_fixture_path(monkeypatch)
    order = []
    calls = []

    monkeypatch.setattr(pipeline, "collect_historical_xg_windows",
                        lambda **kwargs: {"status": "EXECUTED_PARTIAL"})
    monkeypatch.setattr(pipeline, "collect_open_matchday_independent_runs",
                        lambda **kwargs: order.append("AMD324") or {"status": "EXECUTED"})
    def collect(**kwargs):
        order.append("AMD325")
        calls.append(kwargs)
        return {
            "status": "EXECUTED", "sample_quality": {"status": "TARGET_MET"},
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        }
    monkeypatch.setattr(pipeline, "collect_football_data_independent_windows", collect)

    result = pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2027-01-05T20:00:00Z", mc_samples=100,
    )
    assert order == ["AMD324", "AMD325"]
    assert calls == [{
        "home_team_name": "Home FC", "away_team_name": "Away FC",
        "league_shortcut": "bl1", "season_start_year": 2026,
        "kickoff_utc": "2027-01-05T20:00:00Z", "max_attempts": 3,
    }]
    assert result["amd325_football_data"]["status"] == "EXECUTED"
    assert result["amd325_football_data"]["forecast_effect"] == "NONE_DIAGNOSTIC_ONLY"
    assert result["forecast_classes"]["run1_selected_class"] == "1"


def test_amd325_failure_does_not_stop_baseline_or_amd324(monkeypatch):
    _patch_named_fixture_path(monkeypatch)
    monkeypatch.setattr(pipeline, "collect_historical_xg_windows",
                        lambda **kwargs: {"status": "EXECUTED_PARTIAL"})
    monkeypatch.setattr(pipeline, "collect_open_matchday_independent_runs",
                        lambda **kwargs: {"status": "EXECUTED"})
    def fail(**_kwargs):
        raise TimeoutError("football-data source timed out")
    monkeypatch.setattr(pipeline, "collect_football_data_independent_windows", fail)

    result = pipeline.run_pipeline_by_names(
        "Home FC", "Away FC", "bl1", 2026,
        kickoff_utc="2027-01-05T20:00:00Z", mc_samples=100,
    )
    assert result["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
    assert result["amd324_open_matchday"]["status"] == "EXECUTED"
    assert result["amd325_football_data"]["status"] == "SOURCE_OR_COLLECTOR_FAILURE"
    assert result["forecast_classes"]["run1_selected_class"] == "1"
