from datetime import datetime, timedelta, timezone
import pytest
from contract58321_xg_training import XGTrainingError, build_xg_training_rows, train_xg_both, train_xg_run


def matches(n=80):
    start=datetime(2020,1,1,tzinfo=timezone.utc); teams=[str(i) for i in range(8)]; out=[]
    for i in range(n):
        h=teams[i%8]; a=teams[(i*3+1)%8]
        if h==a: a=teams[(i+1)%8]
        k=start+timedelta(days=i)
        out.append({"match_id":f"m{i}","kickoff_utc":k.isoformat(),"home_team_id":h,"away_team_id":a,
            "home_goals":i%4,"away_goals":(i+1)%3,"xg_home":0.7+(i%5)*0.2,
            "xg_away":0.5+(i%4)*0.15,"shots_home":8+i%9,"shots_away":6+i%7,
            "xg_available_at_utc":(k+timedelta(hours=1)).isoformat(),
            "result_available_at_utc":(k+timedelta(hours=2)).isoformat(),
            "source_url":"https://provider.example/match","source_id":f"provider:{i}",
            "dependency_group":f"provider:season:{i//20}","xg_provider":"TestProvider",
            "xg_definition":"test-v1","status":"REAL_PROVIDER_DATA"})
    return out


def test_past_only_run_scopes_are_independent():
    rows=build_xg_training_rows(matches())
    assert rows["RUN1"] and rows["RUN2L"]
    assert "home_all_venue" in rows["RUN1"][0]["scope_features"]
    assert "home_home_only" in rows["RUN2L"][0]["scope_features"]
    assert rows["RUN1"][0]["match_id"] not in rows["RUN1"][0]["feature_match_ids"]["home"]


def test_rejects_missing_availability_and_unverified_provider_data():
    r=matches()[0]; del r["xg_available_at_utc"]
    with pytest.raises(XGTrainingError): build_xg_training_rows([r])
    r=matches()[0]; r["status"]="ESTIMATED"
    with pytest.raises(XGTrainingError): build_xg_training_rows([r])


def test_late_available_xg_is_not_used_for_earlier_fixture():
    rows=matches(); rows[0]["xg_available_at_utc"]="2021-01-01T00:00:00Z"
    built=build_xg_training_rows(rows)
    for run in built.values():
        for row in run:
            assert "m0" not in row["feature_match_ids"]["home"]
            assert "m0" not in row["feature_match_ids"]["away"]


def test_insufficient_xg_data_fails_closed_without_coefficients():
    built=build_xg_training_rows(matches())
    result=train_xg_both(built,kickoff_utc="2022-01-01T00:00:00Z")
    assert result["run1"]["status"]=="BLOCKED_INSUFFICIENT_CHRONOLOGICAL_XG_DATA"
    assert result["run2l"]["status"]=="BLOCKED_INSUFFICIENT_CHRONOLOGICAL_XG_DATA"
    assert result["run1"]["registry"]==[]
    assert result["independence_audit"]["shared_coefficients"] is False


def test_post_cutoff_and_duplicate_rows_are_rejected():
    built=build_xg_training_rows(matches()); rows=built["RUN1"]
    with pytest.raises(XGTrainingError):
        train_xg_run(rows,"RUN1",kickoff_utc="2020-01-01T00:00:00Z")
    with pytest.raises(XGTrainingError):
        train_xg_run(rows+[dict(rows[0])],"RUN1",kickoff_utc="2022-01-01T00:00:00Z")


def test_training_rejects_result_label_published_after_forecast_cutoff():
    rows=build_xg_training_rows(matches())
    rows["RUN1"][0]["result_available_at_utc"]="2025-01-01T00:00:00Z"
    with pytest.raises(XGTrainingError,match="not available by the prediction cutoff"):
        train_xg_run(rows["RUN1"],"RUN1",kickoff_utc="2022-01-01T00:00:00Z")


def test_training_accepts_result_label_after_its_match_but_before_forecast_cutoff():
    rows=build_xg_training_rows(matches())
    # Historical labels are expected to become available after their own kickoff.
    result=train_xg_run(rows["RUN1"],"RUN1",kickoff_utc="2022-01-01T00:00:00Z")
    assert result["status"] in {
        "BLOCKED_INSUFFICIENT_CHRONOLOGICAL_XG_DATA",
        "BLOCKED_XG_HOLDOUT_NOT_BETTER_THAN_RESULTS_BASELINE",
        "EXECUTED_XG_CHRONOLOGICAL_HOLDOUT_VALIDATED",
    }
