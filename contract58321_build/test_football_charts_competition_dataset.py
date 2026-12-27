from __future__ import annotations

from football_charts_competition_dataset import COMPETITION_MAP, normalize_rows


def test_requested_lower_divisions_map_to_distinct_competition_ids():
    assert COMPETITION_MAP[("Spain", "La Liga2")] == "ESP_SEGUNDA"
    assert COMPETITION_MAP[("England", "League Two")] == "ENG_L2"
    assert COMPETITION_MAP[("England", "League One")] == "ENG_L1"
    assert COMPETITION_MAP[("Italy", "Serie C - Group A")] != COMPETITION_MAP[("Italy", "Serie C - Group B")]
    assert COMPETITION_MAP[("Spain", "Primera RFEF - Group 1")] != COMPETITION_MAP[("Spain", "Primera RFEF - Group 2")]


def test_import_preserves_goal_minutes_but_not_unavailable_scoring_side():
    rows = [{
        "country": "England", "league_name": "League Two", "season": "2025-2026",
        "match_date": "2025-08-01", "kickoff_utc": "2025-08-01T14:00:00Z",
        "home_team": "Club A", "away_team": "Club B", "ht_result": "1:0",
        "ft_result": "2:1", "all_goal_times": "12,55,88",
    }]
    source = "a" * 64
    got = normalize_rows(rows, source)
    payload = got["ENG_L2"]["2025-2026"]
    match = payload["matches"][0]
    assert match["provider_season"] == "2025-2026"
    assert match["goal_minutes"] == [12, 55, 88]
    assert match["goal_timeline_status"] == "GOAL_MINUTES_COMPLETE_SIDE_UNKNOWN"
    assert match["score_state_events_status"] == "UNKNOWN_SCORING_SIDE_NOT_IN_DATASET"
    assert match["t10_eligible"] is False
    assert match["source_sha256"] == source


def test_invalid_goal_minutes_remain_unknown_not_fabricated():
    rows = [{
        "country": "Italy", "league_name": "Serie C - Group A", "season": "2024-2025",
        "kickoff_utc": "2024-09-01T12:00:00Z", "home_team": "A", "away_team": "B",
        "ht_result": "0:0", "ft_result": "1:0", "all_goal_times": "n/a",
    }]
    got = normalize_rows(rows, "b" * 64)
    match = got["ITA_SERIE_C_GROUP_A"]["2024-2025"]["matches"][0]
    assert match["goal_minutes"] is None
    assert match["goal_timeline_status"] == "UNKNOWN_INVALID_MINUTE_VALUE"
    assert match["score_state_events_status"] == "UNKNOWN_SCORING_SIDE_NOT_IN_DATASET"
