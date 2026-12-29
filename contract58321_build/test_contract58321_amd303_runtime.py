import math
import pytest
from contract58321_amd303_runtime import predict_xg_rates, apply_xg_rates_to_goal_config, numeric_impact
from contract58321_draw_calibration import train_draw_run, DrawCalibrationError
from contract58321_forecast_archive import _canonical, ArchiveError, _dsn


def _registry(run="RUN1"):
    import hashlib, json
    from datetime import datetime, timedelta, timezone
    scopes=("home_all_venue","away_all_venue") if run=="RUN1" else ("home_home_only","away_away_only")
    train_ids=[f"train-{i}" for i in range(200)]
    holdout_ids=[f"holdout-{i}" for i in range(100)]
    source_ids=[f"provider-record-{i}" for i in range(300)]
    digest=lambda v:hashlib.sha256(json.dumps(v,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()
    baseline_brier,model_brier,baseline_ll,model_ll=.7,.6,1.2,1.1
    validation=digest({"run":run,"train":train_ids,"holdout":holdout_ids,
        "model":[model_brier,model_ll],"baseline":[baseline_brier,baseline_ll]})
    start=datetime(2010,1,1,tzinfo=timezone.utc)
    training_end=(start+timedelta(days=199)).isoformat()
    holdout_start=(start+timedelta(days=200)).isoformat()
    common={"validation_id":validation,"training_n":200,"holdout_n":100,
        "training_match_ids":train_ids,"holdout_match_ids":holdout_ids,
        "training_start_utc":start.isoformat(),"training_end_utc":training_end,
        "holdout_start_utc":holdout_start,"holdout_end_utc":(start+timedelta(days=299)).isoformat(),
        "data_fingerprint":digest(train_ids+holdout_ids),"source_fingerprint":digest(source_ids),
        "source_record_ids":source_ids,"baseline_brier":baseline_brier,"model_brier":model_brier,
        "baseline_logloss":baseline_ll,"model_logloss":model_ll,"ridge":10.0,
        "registry_status":"VALIDATED_HOLDOUT"}
    rows=[]
    for target in ("HOME","AWAY"):
        names=[(scope,feature) for scope in scopes for feature in
            ("xg_for_per_match","xg_against_per_match","shots_for_per_match","shots_against_per_match")]
        means=[1.0]*len(names); scales=[1.0]*len(names)
        factor=1.0 if target=="HOME" else 1.1
        beta=[0.0]+[0.01*factor]*len(names)
        model_hash=digest({"names":names,"means":means,"scales":scales,"beta":beta,"ridge":10.0})
        mid="AMD303-XG-"+model_hash[:16]
        target_common={**common,"model_id":mid,"model_sha256":model_hash}
        rows.append({"run_id":run,"target":target,"scope":"GLOBAL","feature":"__INTERCEPT__",
            "coefficient":0.0,"center":0.0,"scale":1.0,**target_common})
        for i,(scope,feature) in enumerate(names):
            rows.append({"run_id":run,"target":target,"scope":scope,"feature":feature,
                "coefficient":beta[i+1],"center":means[i],"scale":scales[i],**target_common})
    return rows


def _features(scopes):
    return {s:{"xg_for_per_match":1.5,"xg_against_per_match":1.1,
               "shots_for_per_match":12.0,"shots_against_per_match":10.0} for s in scopes}


def test_xg_runtime_consumes_independent_registry_and_changes_rates():
    scopes=("home_all_venue","away_all_venue")
    out=predict_xg_rates(_registry(), "RUN1", _features(scopes), _features(scopes))
    assert out["status"]=="EXECUTED_VALIDATED_XG_RUNTIME"
    assert out["lambda_home"] != pytest.approx(1.0) and out["lambda_away"] != pytest.approx(1.0)
    with pytest.raises(Exception): predict_xg_rates(_registry("RUN2L"),"RUN1",_features(scopes),_features(scopes))


def test_xg_rates_bind_to_native_and_stateful_config_schemas():
    result={"status":"EXECUTED_VALIDATED_XG_RUNTIME","lambda_home":1.7,"lambda_away":0.8}
    assert apply_xg_rates_to_goal_config({"home_lambda":1.0,"away_lambda":1.0},result)=={"home_lambda":1.7,"away_lambda":0.8}
    assert apply_xg_rates_to_goal_config({"home_lambda90":1.0,"away_lambda90":1.0},result)=={"home_lambda90":1.7,"away_lambda90":0.8}


def test_probability_perturbation_audit_detects_consumer_impact():
    out=numeric_impact({"1":.4,"X":.3,"2":.3},{"1":.5,"X":.2,"2":.3})
    assert out["status"]=="NUMERICAL_IMPACT_OBSERVED"
    assert out["l1_change"]==pytest.approx(.2)


def _draw_rows(n=400):
    from datetime import datetime,timedelta,timezone
    start=datetime(2010,1,1,tzinfo=timezone.utc); rows=[]
    for i in range(n):
        d=start+timedelta(days=i)
        v=(i%10)/10
        rows.append({"match_id":f"d{i}","kickoff_utc":d.isoformat(),
            "feature_available_at_utc":(d-timedelta(hours=1)).isoformat(),
            "result_available_at_utc":(d+timedelta(hours=2)).isoformat(),
            "actual_draw":bool(i%2==0),
            "features":{"home_draw_persistence":v,"away_draw_persistence":1-v,
                "home_equalizer_conversion":v,"away_equalizer_conversion":1-v,
                "home_lead_protection_rate":v,"away_lead_protection_rate":1-v},
            "source_ids":[f"provider:{i}"],"status":"REAL_PROVIDER_DATA"})
    return rows


def test_draw_calibration_rejects_late_or_synthetic_rows():
    rows=_draw_rows()
    rows[0]["feature_available_at_utc"]="2011-01-01T00:00:00Z"
    with pytest.raises(DrawCalibrationError): train_draw_run(rows,"RUN1",kickoff_utc="2015-01-01T00:00:00Z")
    rows=_draw_rows(); rows[0]["status"]="SYNTHETIC"
    with pytest.raises(DrawCalibrationError): train_draw_run(rows,"RUN1",kickoff_utc="2015-01-01T00:00:00Z")


def test_draw_calibration_blocks_insufficient_data():
    out=train_draw_run(_draw_rows(50),"RUN1",kickoff_utc="2015-01-01T00:00:00Z")
    assert out["status"]=="BLOCKED_INSUFFICIENT_REAL_EVENT_DATA"
    assert out["registry"]==[]


def test_archive_refuses_missing_database_url(monkeypatch):
    monkeypatch.delenv("CONTRACT58321_ARCHIVE_DATABASE_URL",raising=False)
    monkeypatch.delenv("DATABASE_URL",raising=False)
    with pytest.raises(ArchiveError): _dsn()


def test_archive_canonicalization_is_stable():
    assert _canonical({"b":2,"a":1})==_canonical({"a":1,"b":2})


def test_draw_calibration_can_emit_separate_holdout_artifact_and_registry():
    rows=_draw_rows(500)
    for i,row in enumerate(rows):
        v=(i%100)/100
        row["features"]={
            "home_draw_persistence":v,"away_draw_persistence":1-v,
            "home_equalizer_conversion":v,"away_equalizer_conversion":1-v,
            "home_lead_protection_rate":v,"away_lead_protection_rate":1-v}
        row["actual_draw"]=v>0.5
    out=train_draw_run(rows,"RUN1",kickoff_utc="2015-01-01T00:00:00Z")
    assert out["status"]=="EXECUTED_DRAW_CHRONOLOGICAL_HOLDOUT_VALIDATED"
    assert out["holdout_n"]>=100
    assert len(out["registry"])==6
    assert out["artifact"]["immutable"] is True
    assert out["artifact"]["payload_sha256"]


def test_xg_runtime_rejects_tampered_coefficient_payload():
    registry=_registry()
    registry[1]["coefficient"] += 0.25
    with pytest.raises(Exception, match="coefficient payload"):
        predict_xg_rates(registry,"RUN1",_features(("home_all_venue","away_all_venue")),
                         _features(("home_all_venue","away_all_venue")))


def test_xg_runtime_rejects_forged_or_non_improving_holdout_claim():
    registry=_registry()
    for row in registry:
        if row["target"]=="HOME":
            row["model_brier"]=row["baseline_brier"]
    with pytest.raises(Exception, match="holdout does not beat"):
        predict_xg_rates(registry,"RUN1",_features(("home_all_venue","away_all_venue")),
                         _features(("home_all_venue","away_all_venue")))


def test_xg_runtime_rejects_timezone_naive_validation_windows():
    registry=_registry()
    for row in registry:
        if row["target"]=="HOME":
            row["holdout_start_utc"]="2010-07-20T00:00:00"
    with pytest.raises(Exception, match="invalid chronological proof timestamps"):
        predict_xg_rates(registry,"RUN1",_features(("home_all_venue","away_all_venue")),
                         _features(("home_all_venue","away_all_venue")))
