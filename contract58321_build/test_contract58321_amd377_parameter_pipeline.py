from __future__ import annotations

import pytest

from contract58321_amd377_parameter_pipeline import (
    EvidencePipelineError, FEATURE_REGISTRY, build_report, normalize_matches,
    poisson_score_matrix, wilson, RawSource
)


def fixture_payload():
    matches = []
    for i in range(1, 7):
        matches.append({
            "match_id": f"h{i}", "date": f"2026-12-{i:02d}T12:00:00Z",
            "home_team_id": "H", "away_team_id": f"O{i}",
            "home_goals": 2, "away_goals": 1 if i % 2 else 2, "status": "FINISHED"
        })
        matches.append({
            "match_id": f"a{i}", "date": f"2026-11-{i:02d}T12:00:00Z",
            "home_team_id": f"P{i}", "away_team_id": "A",
            "home_goals": 0, "away_goals": 1, "status": "FINISHED"
        })
    return {"matches": matches}


def source():
    return RawSource("test-source", "synthetic", "synthetic://fixture",
                     "2027-01-02T00:00:00+00:00", "a" * 64, "test")


def test_four_windows_are_derived_from_their_declared_scopes():
    report = build_report(fixture_payload(), "H", "A", source())
    assert report["run1"]["home_all_venues"]["sample_size"] == 6
    assert report["run1"]["away_all_venues"]["sample_size"] == 6
    assert report["run2l"]["home_home_only"]["sample_size"] == 6
    assert report["run2l"]["away_away_only"]["sample_size"] == 6


def test_five_match_minimum_is_not_silently_padded():
    payload = fixture_payload()
    payload["matches"] = payload["matches"][:4]
    report = build_report(payload, "H", "A", source())
    assert report["run1"]["home_all_venues"]["status"] == "INSUFFICIENT_SAMPLE"
    assert report["run1"]["home_all_venues"]["parameters"] == {}


def test_timezone_less_raw_record_is_rejected():
    row = {"match_id":"x","date":"2026-01-01T00:00:00","home_team_id":"A",
           "away_team_id":"B","home_goals":1,"away_goals":0,"status":"FINISHED"}
    with pytest.raises(EvidencePipelineError, match="timezone"):
        normalize_matches([row], "s")


def test_negative_goals_are_rejected():
    row = {"match_id":"x","date":"2026-01-01T00:00:00Z","home_team_id":"A",
           "away_team_id":"B","home_goals":-1,"away_goals":0,"status":"FINISHED"}
    with pytest.raises(EvidencePipelineError):
        normalize_matches([row], "s")


def test_duplicate_ids_are_rejected():
    row = {"match_id":"x","date":"2026-01-01T00:00:00Z","home_team_id":"A",
           "away_team_id":"B","home_goals":1,"away_goals":0,"status":"FINISHED"}
    with pytest.raises(EvidencePipelineError, match="duplicate"):
        normalize_matches([row,row], "s")


def test_draw_probability_is_sum_of_all_equal_scorelines():
    out = poisson_score_matrix(1.4, 1.1, 12)
    assert len(out["draw_scorelines"]) == 13
    assert out["status"] == "DIAGNOSTIC_NOT_CALIBRATED"
    assert out["release_authorized"] is False
    assert out["probabilities_truncated"]["X"] > 0


def test_wilson_interval_is_bounded_and_contains_observed_rate():
    lo, hi = wilson(3, 5)
    assert 0 <= lo <= 0.6 <= hi <= 1


def test_registry_has_explicit_raw_contract_and_method():
    assert "equalizer_access" in FEATURE_REGISTRY
    assert FEATURE_REGISTRY["equalizer_access"]["raw"]
    assert FEATURE_REGISTRY["equalizer_access"]["method"]


def test_results_only_does_not_claim_advanced_features():
    report = build_report(fixture_payload(), "H", "A", source())
    assert "xg_for" in report["uncomputed_unknown"]
    assert "equalizer_access" in report["uncomputed_unknown"]
    assert report["release_status"] == "BLOCKED_NOT_A_FORECAST"


def test_openligadb_adapter_maps_finished_final_score_only():
    from contract58321_amd377_parameter_pipeline import parse_openligadb
    raw = [{
        "MatchID": 101, "MatchDateTimeUTC": "2026-12-01T18:00:00Z",
        "MatchIsFinished": True,
        "Team1": {"TeamId": 10}, "Team2": {"TeamId": 20},
        "MatchResults": [
            {"ResultTypeID": 1, "PointsTeam1": 0, "PointsTeam2": 0},
            {"ResultTypeID": 2, "PointsTeam1": 2, "PointsTeam2": 1}
        ]
    }]
    mapped = parse_openligadb(raw)
    assert mapped[0]["match_id"] == 101
    assert mapped[0]["home_goals"] == 2
    assert mapped[0]["away_goals"] == 1
    assert mapped[0]["status"] == "FINISHED"


def test_openligadb_adapter_does_not_infer_unfinished_scores():
    from contract58321_amd377_parameter_pipeline import parse_openligadb
    raw = [{
        "MatchID": 102, "MatchDateTimeUTC": "2027-01-03T18:00:00Z",
        "MatchIsFinished": False,
        "Team1": {"TeamId": 10}, "Team2": {"TeamId": 20},
        "MatchResults": []
    }]
    mapped = parse_openligadb(raw)
    assert mapped[0]["status"] == "SCHEDULED"
    assert mapped[0]["home_goals"] is None


def test_default_poisson_draw_sum_expands_until_tail_bound_is_met():
    out = poisson_score_matrix(2.8, 2.4)
    assert out["adaptive_cutoff"] is True
    assert out["omitted_tail_mass"] <= 1e-12
    assert out["draw_probability_interval_due_to_tail"][1] - out["draw_probability_interval_due_to_tail"][0] <= 1e-12
    assert len(out["draw_scorelines"]) == out["max_goals_per_team"] + 1


def test_unknown_parameters_are_explicit_not_absent_or_zero():
    report = build_report(fixture_payload(), "H", "A", source())
    item = report["run1"]["home_all_venues"]["unknown_parameters"]["equalizer_access"]
    assert item["value"] is None
    assert item["status"] == "UNKNOWN"
    assert item["required_raw_fields"] == ["goal_events", "score_state_before_goal", "event_minute"]


def test_minimum_sample_must_be_positive():
    with pytest.raises(EvidencePipelineError, match="positive integer"):
        build_report(fixture_payload(), "H", "A", source(), minimum=0)
