from contract58321_chronological_calibration import (
    build_examples, build_fixture_features, predict_candidate, FEATURE_KEYS,
)


def _events(h, a):
    out=[]
    for i in range(h+a):
        if i < h:
            s=(i+1,0)
        else:
            s=(h,i-h+1)
        out.append({"scoreTeam1":s[0],"scoreTeam2":s[1],"matchMinute":10+i*5})
    return out


def _match(day, mid, home, away, hg, ag):
    return {
        "match_id":mid,"kickoff":f"2021-08-{day:02d}T12:00:00Z",
        "season":2021,"finished":True,
        "home_team":{"id":home,"name":f"T{home}"},
        "away_team":{"id":away,"name":f"T{away}"},
        "full_time_score":{"home":hg,"away":ag},
        "goals":_events(hg,ag),
    }


def test_run1_and_run2l_feature_building_is_chronological_and_independent():
    matches=[]
    for day in range(1,7):
        matches.extend([
            _match(day,day*10+1,1,2,2 if day%2 else 1,1),
            _match(day,day*10+2,3,4,0,1 if day%2 else 0),
            _match(day,day*10+3,5,6,1,1 if day%2 else 2),
        ])
    r1=build_examples(matches,"RUN1")
    r2=build_examples(matches,"RUN2L")
    assert len(r1)==3
    assert len(r2)==3
    # Every day-six fixture sees exactly five prior matches for each team;
    # other same-kickoff results are not allowed into its feature vector.
    assert r1[0]["features"]["home_season_matches"]==5
    assert r1[0]["features"]["away_season_matches"]==5
    assert r2[0]["features"]["home_season_matches"]==5
    assert r2[0]["features"]["away_season_matches"]==5
    assert r1[0]["features"]["home_goal_timeline_coverage"]==1.0
    assert r2[0]["features"]["away_goal_timeline_coverage"]==1.0
    assert tuple(r1[0]["features"].keys())==FEATURE_KEYS
    assert tuple(r2[0]["features"].keys())==FEATURE_KEYS


def test_draw_event_features_are_explicit_and_team_perspective_specific():
    matches=[]
    for day in range(1,7):
        m=_match(day,day,1,2,2,2)
        m["goals"]=[
            {"scoreTeam1":1,"scoreTeam2":0,"matchMinute":10},
            {"scoreTeam1":1,"scoreTeam2":1,"matchMinute":30},
            {"scoreTeam1":1,"scoreTeam2":2,"matchMinute":70},
            {"scoreTeam1":2,"scoreTeam2":2,"matchMinute":88},
        ]
        matches.append(m)
    rows=build_examples(matches,"RUN1")
    # Both sides equalize once in each of the five prior matches.
    assert rows[0]["features"]["home_equalizers_per_match"]==1.0
    assert rows[0]["features"]["away_equalizers_per_match"]==1.0

def test_live_fixture_features_use_only_pre_kickoff_history():
    matches=[]
    for day in range(1,7):
        matches.extend([
            _match(day,day*10+1,1,2,2,1),
            _match(day,day*10+2,3,4,1,0),
            _match(day,day*10+3,5,6,0,0),
        ])
    # The day-six results are not available before its kickoff; the fixture
    # cutoff is after day six, so only days one through six may be consumed.
    got=build_fixture_features(matches,1,2,"2021-08-07T12:00:00Z",2021,"RUN1")
    assert got is not None
    assert got["home_season_matches"]==6
    assert got["away_season_matches"]==6
    assert set(got)==set(FEATURE_KEYS)


def test_candidate_consumer_checks_holdout_cutoff_and_keeps_release_blocked():
    coeff={cls:{"__intercept__":0.0,**{k:0.0 for k in FEATURE_KEYS}} for cls in ("1","X","2")}
    model={
        "status":"CALIBRATED_RESULTS_ONLY_CANDIDATE","model_id":"fixture-test",
        "training_end_utc":"2024-12-31T23:59:59Z",
        "holdout_start_utc":"2026-01-01T00:00:00Z",
        "holdout_end_utc":"2026-12-20T23:59:59Z",
        "feature_keys":list(FEATURE_KEYS),"coefficients":coeff,
        "model_holdout":{"brier":0.5,"log_loss":1.0},
        "release_reason":"results-only test",
    }
    registry={"models":{"bl1":{"RUN1":model}}}
    features={k:0.0 for k in FEATURE_KEYS}
    blocked=predict_candidate(registry,"bl1","RUN1",features,"2026-12-20T23:00:00Z")
    assert blocked["status"]=="BLOCKED_HOLDOUT_NOT_BEFORE_FIXTURE"
    allowed=predict_candidate(registry,"bl1","RUN1",features,"2026-12-28T12:00:00Z")
    assert allowed["status"]=="EXECUTED_CALIBRATED_RESULTS_ONLY_CANDIDATE"
    assert allowed["release_authorized"] is False
    assert abs(sum(allowed["probabilities"].values())-1.0)<1e-12
