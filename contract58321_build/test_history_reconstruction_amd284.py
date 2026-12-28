from unittest.mock import patch

from contract58321_history_reconstruction import reconstruct_history_from_open_matchday


def _match(i, venue="home", team="Alpha", opponent="Rival"):
    return {
        "match_id": f"m-{i}", "date": f"2026-12-{20-i:02d}",
        "date_precision": "DAY_ONLY", "team_venue": venue,
        "goals_for": 2 if i % 2 else 1, "goals_against": 1,
        "result": "W", "match_id_type": "DERIVED_FROM_SOURCE_ROW_FIELDS",
        "source_id": "open-matchday:test", "source_url": "https://example.test/data.csv",
        "home": team if venue == "home" else opponent,
        "away": opponent if venue == "home" else team,
    }


def _provider_payload():
    h_all = [_match(i, "home" if i % 2 == 0 else "away", "Alpha", "Opp") for i in range(5)]
    a_all = [_match(i, "away" if i % 2 == 0 else "home", "Beta", "Opp") for i in range(5)]
    h_home = [_match(i, "home", "Alpha", "Opp") for i in range(5)]
    a_away = [_match(i, "away", "Beta", "Opp") for i in range(5)]
    return {
        "status": "EXECUTED", "source_id": "open-matchday:test",
        "source_url": "https://example.test/data.csv",
        "identity": {"competition_folder": "TEST", "season_code": "2627"},
        "source_ledger": [{"source_id": "open-matchday:test", "evidence_class": "REAL_PUBLIC_SOURCE_RESPONSE"}],
        "run1": {"home": {"matches": h_all}, "away": {"matches": a_all}},
        "run2_l": {"home_last_5_home": h_home, "away_last_5_away": a_away},
    }


def test_reconstructs_four_numeric_windows_from_real_rows_without_fabrication():
    with patch("contract58321_history_reconstruction.acquire_open_matchday_features",
               return_value=_provider_payload()):
        result = reconstruct_history_from_open_matchday(
            competition_folder="TEST", season_code="2627",
            home_team_name="Alpha", away_team_name="Beta",
            kickoff_utc="2027-01-05T20:00:00Z", home_team_id=1, away_team_id=2)
    assert result["status"] == "RECONSTRUCTED_TARGET_MET"
    assert result["sample_counts"] == {
        "run1_home_all_venue": 5, "run1_away_all_venue": 5,
        "run2l_home_home": 5, "run2l_away_away": 5}
    assert result["windows"]["run1_home_all_venue"]["metrics"]["metrics"]["draw_rate"] == 0
    assert result["reconstruction_audit"]["synthetic_matches_created"] == 0
    assert result["reconstruction_audit"]["event_timeline_reconstructed"] is False
    assert result["engine_consumption"]["four_engine_execution"] == "NOT_EXECUTED"


def test_empty_provider_rows_do_not_become_zeroes_or_forecast():
    empty = _provider_payload()
    empty["run1"] = {"home": {"matches": []}, "away": {"matches": []}}
    empty["run2_l"] = {"home_last_5_home": [], "away_last_5_away": []}
    with patch("contract58321_history_reconstruction.acquire_open_matchday_features",
               return_value=empty):
        result = reconstruct_history_from_open_matchday(
            competition_folder="TEST", season_code="2627",
            home_team_name="Alpha", away_team_name="Beta",
            kickoff_utc="2027-01-05T20:00:00Z")
    assert result["status"] == "RECONSTRUCTION_NO_VERIFIED_ROWS"
    assert all(v["metrics"]["status"] == "UNKNOWN_NO_VERIFIED_RESULT_ROWS"
               for v in result["windows"].values())
    assert result["engine_consumption"]["prediction_release"].startswith("BLOCKED")
