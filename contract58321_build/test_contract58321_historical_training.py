from datetime import datetime, timedelta, timezone

import pytest

from contract58321_historical_training import (
    TrainingError, build_training_rows, normalize_openligadb_matches,
    train_both, train_run, _class_probs,
)


def historical_matches(n=80):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    teams = [str(i) for i in range(8)]
    for i in range(n):
        h = teams[i % len(teams)]
        a = teams[(i * 3 + 1) % len(teams)]
        if h == a:
            a = teams[(i + 1) % len(teams)]
        rows.append({
            "match_id": f"m{i}", "kickoff_utc": (start + timedelta(days=i)).isoformat(),
            "home_team_id": h, "away_team_id": a,
            "home_goals": (i % 3), "away_goals": ((i + 1) % 3),
            "source_url": "https://api.openligadb.de/getmatchdata/bl1/2024",
            "retrieved_at_utc": (start + timedelta(days=n+1)).isoformat(),
            "feature_available_at_utc": (start + timedelta(days=i, hours=3)).isoformat(),
            "result_available_at_utc": (start + timedelta(days=i, hours=3)).isoformat(),
            "dependency_group": "openligadb:bl1:2024",
            "source_id": f"openligadb:m{i}", "status": "REAL_PROVIDER_DATA",
        })
    return rows


def test_openligadb_normalization_preserves_source_and_score_identity():
    payload = {"matches": [{
        "matchID": 12, "matchDateTimeUTC": "2024-01-01T12:00:00Z",
        "team1": {"teamId": 1}, "team2": {"teamId": 2},
        "matchIsFinished": True,
        "matchResults": [{"resultName": "Endergebnis", "pointsTeam1": 2, "pointsTeam2": 1}],
    }]}
    got = normalize_openligadb_matches(payload,
        source_url="https://api.openligadb.de/getmatchdata/bl1/2024",
        retrieved_at_utc="2024-02-01T00:00:00Z",
        dependency_group="openligadb:bl1:2024")
    assert len(got) == 1
    assert got[0]["match_id"] == "12"
    assert (got[0]["home_goals"], got[0]["away_goals"]) == (2, 1)
    assert got[0]["status"] == "REAL_PROVIDER_DATA"
    assert got[0]["feature_available_at_utc"] is None
    assert got[0]["result_available_at_utc"] is None


def test_feature_builder_uses_only_prior_matches_and_separate_venue_scopes():
    rows = historical_matches()
    built = build_training_rows(rows)
    assert built["RUN1"]
    assert built["RUN2L"]
    first = built["RUN1"][0]
    assert first["scope_features"]["home_all_venue"]["wins_rate"] >= 0
    assert first["feature_available_at_utc"] <= first["kickoff_utc"]
    assert first["result_available_at_utc"] > first["kickoff_utc"]
    assert "home_home_only" in built["RUN2L"][0]["scope_features"]
    assert first["match_id"] not in [x["match_id"] for x in rows[:5]]


def test_openligadb_rows_without_first_publication_times_cannot_enter_training():
    rows = normalize_openligadb_matches(
        {"matches": [{
            "matchID": 88, "matchDateTimeUTC": "2024-01-01T12:00:00Z",
            "team1": {"teamId": 1}, "team2": {"teamId": 2},
            "matchIsFinished": True,
            "matchResults": [{"resultTypeID": 2, "pointsTeam1": 1, "pointsTeam2": 1}],
        }]},
        source_url="https://api.openligadb.de/getmatchdata/bl1/2024",
        retrieved_at_utc="2024-02-01T00:00:00Z",
        dependency_group="openligadb:bl1:2024",
    )
    with pytest.raises(TrainingError, match="publication timestamps are UNKNOWN"):
        build_training_rows(rows)


def test_builder_rejects_missing_or_late_feature_availability():
    rows = historical_matches()
    rows[0]["feature_available_at_utc"] = None
    with pytest.raises(TrainingError, match="publication timestamps are UNKNOWN"):
        build_training_rows(rows)
    rows = historical_matches()
    rows[0]["feature_available_at_utc"] = "2024-01-10T00:00:00Z"
    built = build_training_rows(rows)
    assert all(x["feature_available_at_utc"] <= x["kickoff_utc"] for x in built["RUN1"])


def test_trainer_rejects_feature_and_result_availability_leakage():
    rows = build_training_rows(historical_matches())["RUN1"]
    bad_feature_record = [dict(x) for x in rows]
    bad_feature_record[0]["feature_availability_records"] = [
        dict(v) for v in bad_feature_record[0]["feature_availability_records"]
    ]
    bad_feature_record[0]["feature_availability_records"][0]["feature_available_at_utc"] = "2027-01-01T00:00:00Z"
    with pytest.raises(TrainingError, match="rolling feature source became available after"):
        train_run(bad_feature_record, "RUN1", kickoff_utc="2027-01-01T00:00:00Z")
    rows = build_training_rows(historical_matches())["RUN1"]
    bad_feature = [dict(x) for x in rows]
    bad_feature[0]["feature_available_at_utc"] = "2027-01-01T00:00:00Z"
    with pytest.raises(TrainingError, match="not available by that fixture kickoff"):
        train_run(bad_feature, "RUN1", kickoff_utc="2027-01-01T00:00:00Z")
    bad_result = [dict(x) for x in rows]
    bad_result[0]["result_available_at_utc"] = "2027-01-01T00:00:00Z"
    with pytest.raises(TrainingError, match="not available by the prediction cutoff"):
        train_run(bad_result, "RUN1", kickoff_utc="2026-12-31T00:00:00Z")


def test_training_blocks_insufficient_data_without_emitting_coefficients():
    built = build_training_rows(historical_matches(80))
    got = train_both(built, kickoff_utc="2027-01-01T00:00:00Z")
    assert got["run1"]["status"] == "BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA"
    assert got["run2l"]["status"] == "BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA"
    assert got["run1"]["registry"] == []
    assert got["independence_audit"]["shared_coefficients"] is False


def test_trainer_rejects_post_fixture_rows_and_duplicate_ids():
    built = build_training_rows(historical_matches())
    rows = built["RUN1"]
    with pytest.raises(TrainingError):
        train_run(rows, "RUN1", kickoff_utc="2024-01-01T00:00:00Z")
    duplicate = rows + [dict(rows[0])]
    with pytest.raises(TrainingError):
        train_run(duplicate, "RUN1", kickoff_utc="2027-01-01T00:00:00Z")


def test_independent_poisson_probability_vector_is_normalized():
    p = _class_probs(1.45, 1.10)
    assert set(p) == {"1", "X", "2"}
    assert all(0 <= x <= 1 for x in p.values())
    assert sum(p.values()) == pytest.approx(1.0, abs=1e-12)
