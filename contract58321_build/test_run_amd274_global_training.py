from run_amd274_global_training import classify_run_pair


def run(status, run_id="RUN1"):
    scope = ("RUN1_ALL_VENUE_LAST_5_PER_TEAM" if run_id == "RUN1"
             else "RUN2L_INDEPENDENT_HOME_LAST_5_AND_AWAY_LAST_5")
    fingerprint = "a" * 64 if run_id == "RUN1" else "b" * 64
    return {
        "status": status, "run_id": run_id, "training_scope": scope,
        "model_id": f"model-{run_id}",
        "training_sample_fingerprint": fingerprint,
        "training_sample_count": 250,
    }


def test_two_present_but_blocked_runs_are_not_reported_as_paired():
    status, audit = classify_run_pair({
        "RUN1": run("BLOCKED_ROLLING_ORIGIN_METRICS_NOT_CONFIDENTLY_BETTER"),
        "RUN2L": run("BLOCKED_INSUFFICIENT_ROLLING_ORIGIN_HOLDOUT", "RUN2L"),
    })
    assert status == "UNVALIDATED"
    assert audit["both_runs_independently_validated"] is False


def test_two_historical_diagnostics_form_only_a_historical_pair():
    status, audit = classify_run_pair({
        "RUN1": run("ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"),
        "RUN2L": run("ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY", "RUN2L"),
    })
    assert status == "PAIRED_HISTORICAL_DIAGNOSTIC_ONLY"
    assert audit["both_runs_independently_validated"] is True
    assert audit["production_candidate_pair"] is False


def test_two_candidates_form_a_candidate_pair_but_not_release_authorization():
    status, audit = classify_run_pair({
        "RUN1": run("ROLLING_ORIGIN_VALIDATED_CANDIDATE"),
        "RUN2L": run("ROLLING_ORIGIN_VALIDATED_CANDIDATE", "RUN2L"),
    })
    assert status == "PAIRED_PRODUCTION_CANDIDATE"
    assert audit["production_candidate_pair"] is True


def test_one_valid_run_is_partial_validation():
    status, audit = classify_run_pair({
        "RUN1": run("ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"),
        "RUN2L": run("BLOCKED_INSUFFICIENT_ROLLING_ORIGIN_HOLDOUT", "RUN2L"),
    })
    assert status == "PARTIAL_VALIDATION"
    assert audit["both_runs_independently_validated"] is False


def test_missing_runs_are_not_silently_defaulted_to_a_pair():
    assert classify_run_pair({})[0] == "NO_RUNS"
    assert classify_run_pair({"RUN1": run("BLOCKED")})[0] == "PARTIAL"


from contract58321_chronological_calibration import (
    FEATURE_KEYS, _features, _team_features, _valid_score,
)


def test_unknown_behavior_opponent_and_season_inputs_remain_marked_missing():
    rows = [
        {"venue": "home", "gf": 0, "ga": 0, "opponent_id": str(i), "goals": []}
        for i in range(5)
    ]
    team = _team_features(rows, [], {})
    assert team["recent_opponent_ppg"] is None
    assert team["season_ppg"] is None
    assert team["equalizers_per_match"] == 0.0  # observed zero: complete 0-0 timelines
    assert team["lead_protection_rate"] is None  # denominator absent, not a 0% rate


def test_feature_vector_emits_explicit_missingness_flags():
    home = [{"venue": "home", "gf": 0, "ga": 0, "opponent_id": str(i), "goals": []} for i in range(5)]
    away = [{"venue": "away", "gf": 0, "ga": 0, "opponent_id": str(i + 10), "goals": []} for i in range(5)]
    features = _features(
        {"H": home, "A": away}, {}, {},
        {"played": 0.0, "home_goals": 0.0, "away_goals": 0.0, "home_wins": 0.0, "draws": 0.0},
        "H", "A", 2026, "RUN1",
    )
    assert features is not None
    assert set(FEATURE_KEYS) == set(features)
    assert features["home_recent_opponent_ppg__missing"] == 1.0
    assert features["home_recent_opponent_ppg"] is None  # raw feature remains UNKNOWN until train-only imputation
    assert features["league_draw_rate__missing"] == 1.0
    assert features["home_equalizers_per_match__missing"] == 0.0
    assert features["home_equalizers_per_match"] == 0.0  # genuinely observed zero


def test_invalid_non_integer_scores_are_rejected_not_truncated():
    assert _valid_score({"finished": True, "full_time_score": {"home": 1.7, "away": 0}}) is None
    assert _valid_score({"finished": True, "full_time_score": {"home": True, "away": 0}}) is None
    assert _valid_score({"finished": True, "full_time_score": {"home": 2, "away": 1}}) == (2, 1)


def test_event_rates_use_only_rows_with_verified_timeline_coverage():
    from contract58321_chronological_calibration import _team_features
    rows = [{
        "venue": "home", "gf": 1, "ga": 0, "opponent_id": None,
        "goals": [{"scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 10}],
    }] + [
        {"venue": "home", "gf": 1, "ga": 0, "opponent_id": None, "goals": []}
        for _ in range(4)
    ]
    features = _team_features(rows, [], {})
    assert features["goal_timeline_coverage"] == 0.2
    assert features["lead_opportunities_per_match"] == 1.0
    assert features["equalizers_per_match"] == 0.0


def test_cross_source_keys_do_not_collapse_two_exact_same_day_fixtures():
    from contract58321_chronological_calibration import _cross_source_match_key
    base = {
        "competition_id": "LEAGUE_X", "match_date": "2026-10-10",
        "home_team": {"id": 1}, "away_team": {"id": 2},
    }
    first = {**base, "kickoff": "2026-10-10T12:00:00+00:00", "_amd274_disambiguated_kickoff": "2026-10-10T12:00:00+00:00"}
    second = {**base, "kickoff": "2026-10-10T18:00:00+00:00", "_amd274_disambiguated_kickoff": "2026-10-10T18:00:00+00:00"}
    assert _cross_source_match_key(first) != _cross_source_match_key(second)


def test_unknown_opponent_strength_does_not_abort_five_match_profile():
    from contract58321_strength_draw_audit import build_run_profile
    kickoff = "2026-12-28T12:00:00+00:00"
    def sample(side):
        return [{
            "match_id": f"{side}-{i}",
            "date": f"2026-12-{27-i:02d}T12:00:00+00:00",
            "venue": "HOME" if side == "H" else "AWAY",
            "source_id": "public-results-source",
            "goals_for": 1 if i == 0 else 0,
            "goals_against": 0,
            "opponent_strength": None,
            "opponent_strength_status": "UNKNOWN_INSUFFICIENT_OPPONENT_HISTORY",
        } for i in range(5)]
    profile = build_run_profile(
        run_id="RUN1", kickoff_utc=kickoff,
        home_rows=sample("H"), away_rows=sample("A"),
    )
    home = profile["home"]["features"]
    assert home["opponent_strength_mean"] is None
    assert home["opponent_strength_coverage"] == 0.0
    assert profile["forecast_status"] == "BLOCKED_NO_CHRONOLOGICALLY_VALIDATED_STRENGTH_DRAW_COEFFICIENTS"


def test_opponent_strength_asof_table_deduplicates_match_ids():
    from contract58321_opponent_strength import asof_team_table
    matches = [{
        "match_id": f"M{i}", "kickoff": f"2026-12-{20-i:02d}T12:00:00+00:00",
        "finished": True, "home_team": {"id": 1}, "away_team": {"id": 2 + i},
        "full_time_score": {"home": 1, "away": 0},
    } for i in range(5)]
    duplicate = dict(matches[0])
    table = asof_team_table(matches + [duplicate], "2026-12-28T12:00:00+00:00")
    assert table["ratings"]["1"]["played"] == 5
    assert table["source_match_ids"] == [f"M{i}" for i in range(5)]


def test_opponent_strength_asof_table_excludes_conflicting_duplicate_ids():
    from contract58321_opponent_strength import asof_team_table
    matches = [{
        "match_id": f"M{i}", "kickoff": f"2026-12-{20-i:02d}T12:00:00+00:00",
        "finished": True, "home_team": {"id": 1}, "away_team": {"id": 2 + i},
        "full_time_score": {"home": 1, "away": 0},
    } for i in range(6)]
    conflict = dict(matches[0])
    conflict["full_time_score"] = {"home": 0, "away": 1}
    table = asof_team_table(matches + [conflict], "2026-12-28T12:00:00+00:00")
    assert table["conflicting_duplicate_match_ids_excluded"] == ["M0"]
    assert table["ratings"]["1"]["played"] == 5
    assert "M0" not in table["source_match_ids"]


def test_model_imputation_is_learned_from_training_only_and_reused_for_missing_values():
    from contract58321_chronological_calibration import _feature_matrix
    train = [
        {"features": {"signal": 1.0, "signal__missing": 0.0}},
        {"features": {"signal": None, "signal__missing": 1.0}},
        {"features": {"signal": 3.0, "signal__missing": 0.0}},
    ]
    matrix, imputation = _feature_matrix(train, ["signal", "signal__missing"])
    assert imputation["signal"] == 2.0
    assert matrix[:, 0].tolist() == [1.0, 2.0, 3.0]
    live = [{"features": {"signal": None, "signal__missing": 1.0}}]
    live_matrix, reused = _feature_matrix(live, ["signal", "signal__missing"], imputation)
    assert reused == imputation
    assert live_matrix[0, 0] == 2.0
    assert live_matrix[0, 1] == 1.0


def test_model_matrix_rejects_boolean_values_as_numeric_evidence():
    from contract58321_chronological_calibration import _feature_matrix
    examples = [{"features": {"signal": True}}]
    try:
        _feature_matrix(examples, ["signal"])
    except ValueError as exc:
        assert "boolean" in str(exc)
    else:
        raise AssertionError("boolean input must not be coerced into a numeric model feature")


def test_validated_status_without_independent_run_identity_is_not_a_valid_pair():
    status, audit = classify_run_pair({
        "RUN1": {"status": "ROLLING_ORIGIN_VALIDATED_CANDIDATE"},
        "RUN2L": run("ROLLING_ORIGIN_VALIDATED_CANDIDATE", "RUN2L"),
    })
    assert status == "PARTIAL_VALIDATION"
    assert audit["RUN1"]["independent_identity_verified"] is False
    assert audit["both_runs_independently_validated"] is False


def test_two_validated_runs_with_reused_model_identity_are_not_independent():
    run1 = run("ROLLING_ORIGIN_VALIDATED_CANDIDATE", "RUN1")
    run2l = run("ROLLING_ORIGIN_VALIDATED_CANDIDATE", "RUN2L")
    run2l["model_id"] = run1["model_id"]
    run2l["training_sample_fingerprint"] = run1["training_sample_fingerprint"]
    status, audit = classify_run_pair({"RUN1": run1, "RUN2L": run2l})
    assert status == "UNVALIDATED"
    assert audit["both_runs_independently_validated"] is False
    assert audit["model_ids_distinct"] is False


def test_every_user_requested_competition_is_in_global_coverage_scope():
    from run_amd274_global_training import TARGET_COMPETITION_IDS
    required = {
        "ENG_L1", "ENG_L2", "ITA_SERIE_B", "ITA_SERIE_C_GROUP_A", "ITA_SERIE_C_GROUP_B",
        "POR_LIGA2", "POR_LIGA3", "ESP_SEGUNDA", "ESP_PRIMERA_RFEF_GROUP_1",
        "ESP_PRIMERA_RFEF_GROUP_2", "FRA_LIGUE2", "FRA_NATIONAL", "TUR_1_LIG",
        "BRA_SERIE_A", "BRA_SERIE_B", "BRA_SERIE_C", "USA_MLS",
    }
    assert required <= TARGET_COMPETITION_IDS
