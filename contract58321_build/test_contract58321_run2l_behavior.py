from contract58321_run2l_behavior import build_run2l_behavior_features


def test_partial_run2l_samples_return_unknown_behavior_not_exception_or_zero():
    result = build_run2l_behavior_features(
        [{"match_id": "home-1"}] * 4,
        [{"match_id": "away-1"}] * 2,
    )
    assert result["status"] == "PARTIAL_LOW_SAMPLE"
    assert result["features"] == []
    assert result["sample_quality"]["actual_counts"] == {
        "home_team_home": 4, "away_team_away": 2,
    }
    assert "UNKNOWN" in result["policy"]


def test_empty_run2l_behavior_samples_are_not_fabricated():
    result = build_run2l_behavior_features([], [])
    assert result["status"] == "PARTIAL_LOW_SAMPLE"
    assert result["features"] == []
    assert result["sample_quality"]["actual_counts"] == {
        "home_team_home": 0, "away_team_away": 0,
    }
