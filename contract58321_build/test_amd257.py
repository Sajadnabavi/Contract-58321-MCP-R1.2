from contract58321_amd257 import _metrics


def test_metrics_are_transparent_arithmetic():
    rows = [
        {"result": "W", "goals_for": 2, "goals_against": 0},
        {"result": "D", "goals_for": 1, "goals_against": 1},
        {"result": "L", "goals_for": 0, "goals_against": 2},
        {"result": "W", "goals_for": 3, "goals_against": 1},
        {"result": "D", "goals_for": 0, "goals_against": 0},
    ]
    got = _metrics(rows)
    assert got["sample_size"] == 5
    assert (got["wins"], got["draws"], got["losses"]) == (2, 2, 1)
    assert got["points_per_match"] == 1.6
    assert got["goals_for_per_match"] == 1.2
    assert got["goals_against_per_match"] == 0.8
    assert got["status"] == "VERIFIED_DERIVED"


def test_metrics_reject_incomplete_sample():
    try:
        _metrics([{"result": "W", "goals_for": 1, "goals_against": 0}] * 4)
    except ValueError as exc:
        assert "five" in str(exc)
    else:
        raise AssertionError("sample smaller than five must fail")
