from datetime import datetime, timedelta, timezone
import pytest

from contract58321_draw_calibration import DrawCalibrationError, train_draw_run


def _row(i, *, feature_available=None, result_available=None):
    kickoff=datetime(2020,1,1,tzinfo=timezone.utc)+timedelta(days=i)
    return {
        "match_id":f"draw-{i}",
        "kickoff_utc":kickoff.isoformat(),
        "feature_available_at_utc":(feature_available or kickoff-timedelta(minutes=1)).isoformat(),
        "result_available_at_utc":(result_available or kickoff+timedelta(hours=2)).isoformat(),
        "actual_draw":bool(i%2),
        "features":{
            "home_draw_persistence":0.2,"away_draw_persistence":0.3,
            "home_equalizer_conversion":0.4,"away_equalizer_conversion":0.5,
            "home_lead_protection_rate":0.6,"away_lead_protection_rate":0.7,
        },
        "source_ids":[f"provider:{i}"],
        "status":"REAL_PROVIDER_DATA",
    }


def test_result_label_may_be_published_after_its_match_but_before_forecast_cutoff():
    rows=[_row(i) for i in range(20)]
    result=train_draw_run(rows,"RUN1",kickoff_utc="2021-01-01T00:00:00Z")
    assert result["status"]=="BLOCKED_INSUFFICIENT_REAL_EVENT_DATA"
    assert result["training_n"]==16


def test_result_label_after_forecast_cutoff_is_rejected():
    rows=[_row(0,result_available=datetime(2025,1,1,tzinfo=timezone.utc))]
    with pytest.raises(DrawCalibrationError,match="not available by the prediction cutoff"):
        train_draw_run(rows,"RUN1",kickoff_utc="2022-01-01T00:00:00Z")


def test_features_published_after_historical_kickoff_are_rejected():
    kickoff=datetime(2020,1,1,tzinfo=timezone.utc)
    rows=[_row(0,feature_available=kickoff+timedelta(minutes=1))]
    with pytest.raises(DrawCalibrationError,match="not available by the historical match kickoff"):
        train_draw_run(rows,"RUN1",kickoff_utc="2022-01-01T00:00:00Z")
