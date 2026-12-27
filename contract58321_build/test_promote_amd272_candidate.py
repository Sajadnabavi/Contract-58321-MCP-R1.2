from promote_amd272_candidate import promote


def _model(run):
    keys=["f1","f2"]
    return {
        "status":"ROLLING_ORIGIN_VALIDATED_CANDIDATE",
        "live_identity_verified":True,
        "model_id":run,
        "training_end_utc":"2025-05-01T00:00:00Z",
        "validation_end_utc":"2026-12-20T00:00:00Z",
        "feature_keys":keys,
        "coefficients":{c:{"__intercept__":0.0,"f1":0.1,"f2":0.2} for c in ("1","X","2")},
        "model_holdout":{"n":300,"brier":0.60,"log_loss":1.0},
        "baseline_holdout":{"n":300,"brier":0.65,"log_loss":1.1},
        "bootstrap_delta":{"brier_delta_95pct":[-0.08,-0.01],"log_loss_delta_95pct":[-0.1,-0.01]},
    }


def test_promote_requires_both_independent_runs_and_significant_metrics():
    candidate={"models":{"bl1":{"RUN1":_model("r1"),"RUN2L":_model("r2")},
                         "bl2":{"RUN1":_model("r1")}}}
    got=promote(candidate,"sha-test")
    assert got["accepted_leagues"]==["bl1"]
    assert set(got["models"]["bl1"])=={"RUN1","RUN2L"}
    assert got["release_authorized"] is False


def test_promote_blocks_pair_if_either_run_fails_holdout():
    bad=_model("r2")
    bad["bootstrap_delta"]["log_loss_delta_95pct"]=[-0.1,0.01]
    candidate={"models":{"bl1":{"RUN1":_model("r1"),"RUN2L":bad}}}
    got=promote(candidate)
    assert got["accepted_leagues"]==[]



def test_promote_blocks_cross_provider_identity_unverified_models():
    bad=_model("r1")
    bad["live_identity_verified"]=False
    got=promote({"models":{"bl1":{"RUN1":bad,"RUN2L":_model("r2")}}})
    assert got["accepted_leagues"]==[]
