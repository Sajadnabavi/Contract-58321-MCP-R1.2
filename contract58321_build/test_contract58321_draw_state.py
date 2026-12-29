from datetime import datetime,timedelta,timezone
import pytest
from contract58321_draw_state import DrawStateError,build_draw_state_package,apply_draw_state_registry


def rows(prefix,venue):
    now=datetime(2026,12,27,tzinfo=timezone.utc);out=[]
    for i in range(5):
        team=10 if venue=="home" else 20;opp=20 if venue=="home" else 10
        home_is=venue=="home"
        # A team scores first, opponent equalizes, then team attacks while level.
        ev=[
          {"event_id":f"{prefix}-{i}-g1","minute":10,"type":"goal","team_id":opp,"score_state_before":"level","score_state_after":"trailing"},
          {"event_id":f"{prefix}-{i}-s1","minute":30,"type":"shot","team_id":team,"score_state_before":"trailing"},
          {"event_id":f"{prefix}-{i}-g2","minute":80,"type":"goal","team_id":team,"score_state_before":"trailing","score_state_after":"level"},
          {"event_id":f"{prefix}-{i}-g3","minute":85,"type":"goal","team_id":team,"score_state_before":"level","score_state_after":"leading"},
          {"event_id":f"{prefix}-{i}-g4","minute":90,"type":"goal","team_id":opp,"score_state_before":"leading","score_state_after":"level"},
        ]
        out.append({"match_id":f"{prefix}-{i}","match_utc":(now-timedelta(days=i+1)).isoformat(),
          "source_id":f"src-{prefix}-{i}","evidence_record_id":f"ev-{prefix}-{i}",
          "team_id":team,"opponent_team_id":opp,"team_is_home":home_is,"venue":venue,
          "events_complete":True,"match_duration_minutes":95,"events":ev})
    return out


def pkg():
    return build_draw_state_package(kickoff_utc="2026-12-28T20:00:00+00:00",run1_home=rows("r1h","home"),run1_away=rows("r1a","away"),
      run2l_home_home=rows("r2h","home"),run2l_away_away=rows("r2a","away"))


def test_draw_state_features_are_derived_independently_for_both_runs():
    p=pkg()
    assert p["status"]=="VERIFIED_DERIVED_DESCRIPTIVE"
    assert p["run1"]["home"]["features"]["draw_persistence"]["value"]==pytest.approx(20/95)
    assert p["run1"]["home"]["features"]["equalizer_conversion"]["value"]==pytest.approx(1.0)
    assert p["run1"]["home"]["features"]["lead_protection_rate"]["value"]==pytest.approx(0.0)
    assert p["run2l"]["away"]["venue_scope"]=="away"


def test_draw_state_missing_registry_is_not_silently_zero_or_applied():
    got=apply_draw_state_registry(pkg(),"RUN1",None,"2026-12-28T20:00:00+00:00")
    assert got["status"]=="BLOCKED_NO_VALIDATED_DRAW_COEFFICIENTS"
    assert got["state_effects"] is None


def test_draw_state_rejects_incomplete_event_timeline():
    bad=rows("bad","home");bad[0]["events_complete"]=False
    with pytest.raises(DrawStateError):
        build_draw_state_package(kickoff_utc="2026-12-28T20:00:00+00:00",run1_home=bad,run1_away=rows("a","away"),
          run2l_home_home=rows("b","home"),run2l_away_away=rows("c","away"))


def test_draw_state_registry_requires_all_six_consumers_and_holdout_validation():
    p=pkg()
    base={"run_id":"RUN1","side":"home","feature":"draw_persistence","coefficient":0.1,
      "center":0.5,"scale":0.1,"dependency_group":"draw-persistence-home",
      "model_id":"frozen-state-model","validation_id":"chronological-holdout",
      "training_end_utc":"2025-01-01T00:00:00+00:00","holdout_start_utc":"2025-01-02T00:00:00+00:00",
      "holdout_end_utc":"2026-12-01T00:00:00+00:00","holdout_n":500,
      "baseline_brier":0.22,"model_brier":0.20,"baseline_logloss":1.05,"model_logloss":0.98}
    partial=[{**base,"side":"home" if k.endswith(".home") else "away","parameter":k,"dependency_group":k} for k in
      ("home_leading.home","home_leading.away","home_trailing.home","home_trailing.away","level.home")]
    got=apply_draw_state_registry(p,"RUN1",partial,"2026-12-28T20:00:00+00:00")
    assert got["status"]=="BLOCKED_INCOMPLETE_STATE_PARAMETER_REGISTRY"
    assert got["state_effects"] is None


def test_draw_state_rejects_post_kickoff_events():
    bad=rows("future","home")
    bad[0]["match_utc"]="2026-12-29T00:00:00+00:00"
    with pytest.raises(DrawStateError):
        build_draw_state_package(kickoff_utc="2026-12-28T20:00:00+00:00",run1_home=bad,
          run1_away=rows("a","away"),run2l_home_home=rows("b","home"),run2l_away_away=rows("c","away"))


def test_validated_draw_parameters_reach_stateful_match_config():
    from contract58321_draw_state import build_stateful_match_config
    p=pkg()
    base={"run_id":"RUN1","side":"home","feature":"draw_persistence","coefficient":0.01,
      "center":0.5,"scale":0.1,"model_id":"frozen-state-model","validation_id":"chronological-holdout",
      "training_end_utc":"2025-01-01T00:00:00+00:00","holdout_start_utc":"2025-01-02T00:00:00+00:00",
      "holdout_end_utc":"2026-12-01T00:00:00+00:00","holdout_n":500,
      "baseline_brier":0.22,"model_brier":0.20,"baseline_logloss":1.05,"model_logloss":0.98}
    params=("home_leading.home","home_leading.away","home_trailing.home","home_trailing.away","level.home","level.away")
    registry=[{**base,"side":"home" if k.endswith(".home") else "away","parameter":k,"dependency_group":k} for k in params]
    got=build_stateful_match_config(package=p,run_id="RUN1",registry=registry,
      kickoff_utc="2026-12-28T20:00:00+00:00",home_lambda90=1.4,away_lambda90=1.1,
      seed=58321,simulations=1000)
    assert got["status"]=="EXECUTED_VALIDATED_DRAW_STATE_EFFECTS"
    assert got["numeric_consumer"]=="contract58321_stateful.MatchConfig.state_effects"
    assert got["numeric_effect_applied"] is True
    assert got["config"].state_effects["home_leading"][0] != 0.0


def test_draw_state_rejects_goal_transition_that_does_not_match_scorer():
    bad=rows("bad-transition","home")
    bad[0]["events"][0]["score_state_after"]="leading"
    with pytest.raises(DrawStateError,match="inconsistent with scorer"):
        build_draw_state_package(kickoff_utc="2026-12-28T20:00:00+00:00",
          run1_home=bad,run1_away=rows("a","away"),
          run2l_home_home=rows("b","home"),run2l_away_away=rows("c","away"))


def test_draw_state_rejects_goal_from_unidentified_team():
    bad=rows("unknown-scorer","home")
    bad[0]["events"][0]["team_id"]=999
    with pytest.raises(DrawStateError,match="scorer must match"):
        build_draw_state_package(kickoff_utc="2026-12-28T20:00:00+00:00",
          run1_home=bad,run1_away=rows("a","away"),
          run2l_home_home=rows("b","home"),run2l_away_away=rows("c","away"))


def test_draw_state_rejects_duplicate_event_ids():
    bad=rows("duplicate-event","home")
    bad[0]["events"][1]["event_id"]=bad[0]["events"][0]["event_id"]
    with pytest.raises(DrawStateError,match="unique non-empty"):
        build_draw_state_package(kickoff_utc="2026-12-28T20:00:00+00:00",
          run1_home=bad,run1_away=rows("a","away"),
          run2l_home_home=rows("b","home"),run2l_away_away=rows("c","away"))
