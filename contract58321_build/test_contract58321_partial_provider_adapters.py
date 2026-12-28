from unittest.mock import patch

import contract58321_free_feature_builder as free_builder
import contract58321_football_data_adapter as football_adapter


def _match(mid, venue, day, gf=1, ga=0):
    return {
        "match_id": mid, "date": f"2026-12-{day:02d}T12:00:00Z",
        "venue": venue, "goals_for": gf, "goals_against": ga,
        "result": "W" if gf > ga else "D" if gf == ga else "L",
        "status": "REAL_PROVIDER_DATA",
    }


def test_free_openligadb_builder_returns_partial_real_samples_not_exception():
    home = {
        "all_recent": [_match("h1", "home", 20), _match("h2", "away", 18)],
        "home_recent": [_match("hh1", "home", 20)],
    }
    away = {
        "all_recent": [_match("a1", "away", 21), _match("a2", "home", 17)],
        "away_recent": [_match("aa1", "away", 21), _match("aa2", "away", 15)],
    }
    snapshot = {"source_url": "https://api.openligadb.de/getmatchdata/test/2026",
                "retrieved_at_utc": "2026-12-27T10:00:00Z", "license": "ODbL"}
    with patch.object(free_builder, "fetch_league_matches", return_value=snapshot), \
         patch.object(free_builder, "resolve_team_names", return_value={
             "home_team": {"id": 1, "name": "Home FC"},
             "away_team": {"id": 2, "name": "Away FC"}}), \
         patch.object(free_builder, "team_form", side_effect=[home, away]):
        result = free_builder.build_openligadb_features(
            "Home FC", "Away FC", "test", 2026, "2026-12-28T20:00:00Z")

    assert result["status"] == "EXECUTED_PARTIAL_LOW_SAMPLE"
    assert result["sample_quality"]["actual_counts"] == {
        "run1_home_all_venue": 2, "run1_away_all_venue": 2,
        "run2l_home_home": 1, "run2l_away_away": 2,
    }
    assert result["derived_features"]["run2l_home_home"]["status"] == "ESTIMATED_PARTIAL_LOW_SAMPLE"
    assert result["derived_features"]["run2l_home_home"]["sample_target_met"] is False
    assert result["unknown_or_unavailable"]["lineups_player_minutes_and_injuries"] == "UNKNOWN"


def test_free_openligadb_builder_keeps_empty_windows_unknown():
    empty = {"all_recent": [], "home_recent": [], "away_recent": []}
    snapshot = {"source_url": "https://api.openligadb.de/getmatchdata/test/2026",
                "retrieved_at_utc": "2026-12-27T10:00:00Z", "license": "ODbL"}
    with patch.object(free_builder, "fetch_league_matches", return_value=snapshot), \
         patch.object(free_builder, "resolve_team_names", return_value={
             "home_team": {"id": 1, "name": "Home FC"},
             "away_team": {"id": 2, "name": "Away FC"}}), \
         patch.object(free_builder, "team_form", return_value=empty):
        result = free_builder.build_openligadb_features(
            "Home FC", "Away FC", "test", 2026, "2026-12-28T20:00:00Z")

    assert result["sample_quality"]["status"] == "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY"
    assert result["derived_features"]["run1_home"]["status"] == "UNKNOWN_NO_VERIFIED_MATCHES"
    assert result["derived_features"]["run1_home"]["metrics"] is None


def test_football_data_run2l_adapter_returns_partial_counts_without_raising():
    home_source = {"source_id": "home-src", "url": "https://api.football-data.org/v4/teams/1/matches"}
    away_source = {"source_id": "away-src", "url": "https://api.football-data.org/v4/teams/2/matches"}
    home_rows = [_match("hh1", "home", 20), _match("hh2", "home", 18)]
    away_rows = [_match("aa1", "away", 21)]
    with patch.object(football_adapter, "fetch_team_matches", side_effect=[
        {"home_recent": home_rows, "source": home_source, "limitations": ["results only"]},
        {"away_recent": away_rows, "source": away_source, "limitations": ["results only"]},
    ]):
        result = football_adapter.acquire_run2l_samples(1, 2, "2026-12-28T20:00:00Z")

    assert result["status"] == "PARTIAL_LOW_SAMPLE"
    assert result["sample_quality"]["actual_counts"] == {
        "home_team_home": 2, "away_team_away": 1,
    }
    assert len(result["home_team_home"]) == 2
    assert len(result["away_team_away"]) == 1


def test_football_data_empty_windows_remain_unknown():
    source = {"source_id": "src", "url": "https://api.football-data.org/v4/teams/1/matches"}
    with patch.object(football_adapter, "fetch_team_matches", return_value={
        "home_recent": [], "away_recent": [], "source": source, "limitations": []}):
        result = football_adapter.acquire_run2l_samples(1, 2, "2026-12-28T20:00:00Z")
    assert result["status"] == "UNKNOWN_NO_ELIGIBLE_MATCHES"
    assert result["home_team_home"] == []
    assert result["away_team_away"] == []
