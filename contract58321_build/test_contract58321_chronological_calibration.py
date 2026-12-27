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
        "status":"ROLLING_ORIGIN_VALIDATED_CANDIDATE","model_id":"fixture-test",
        "training_end_utc":"2024-12-31T23:59:59Z",
        "validation_end_utc":"2026-12-20T23:59:59Z",
        "feature_keys":list(FEATURE_KEYS),"coefficients":coeff,
        "feature_imputation_values":{k:0.0 for k in FEATURE_KEYS},
        "model_holdout":{"brier":0.5,"log_loss":1.0},
        "release_reason":"results-only test",
    }
    registry={"models":{"bl1":{"RUN1":model}}}
    features={k:0.0 for k in FEATURE_KEYS}
    features["home_recent_opponent_ppg"]=None
    features["home_recent_opponent_ppg__missing"]=1.0
    blocked=predict_candidate(registry,"bl1","RUN1",features,"2026-12-20T23:00:00Z")
    assert blocked["status"]=="BLOCKED_VALIDATION_WINDOW_NOT_BEFORE_FIXTURE"
    allowed=predict_candidate(registry,"bl1","RUN1",features,"2026-12-28T12:00:00Z")
    assert allowed["status"]=="EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE"
    assert allowed["release_authorized"] is False
    assert abs(sum(allowed["probabilities"].values())-1.0)<1e-12



def test_nested_competition_history_loads_and_deduplicates_across_free_sources(tmp_path):
    import json
    from contract58321_chronological_calibration import load_history_matches, _load_matches

    data = tmp_path / "data"
    global_root = data / "football_charts_global" / "ENG_L2"
    api_root = data / "multi_region_competitions" / "ENG_L2"
    openfootball_root = data / "openfootball_global" / "ENG_L2"
    global_root.mkdir(parents=True)
    api_root.mkdir(parents=True)
    openfootball_root.mkdir(parents=True)
    common = {
        "competition_id": "ENG_L2",
        "kickoff": "2025-08-01T14:00:00+00:00",
        "home_team": {"id": 101, "name": "Club A"},
        "away_team": {"id": 202, "name": "Club B"},
        "finished": True,
        "full_time_score": {"home": 2, "away": 1},
    }
    dataset_match = {
        **common,
        "match_id": "dataset-match-1",
        "source_provider": "Football Charts Open Dataset",
        "goal_minutes": [12, 55, 88],
        "goal_timeline_status": "GOAL_MINUTES_COMPLETE_SIDE_UNKNOWN",
    }
    api_match = {
        **common,
        "match_id": "api-match-1",
        "source_provider": "FootballChartsAPI",
        "first_goal_minute": 12,
        "goal_timeline_status": "PARTIAL_FIRST_GOAL_ONLY",
    }
    openfootball_match = {
        **common,
        "match_id": "openfootball-match-1",
        "kickoff": "2025-08-01T00:00:00Z",
        "match_date": "2025-08-01",
        "kickoff_precision": "DATE_ONLY",
        "source_provider": "OpenFootballJSON",
        "goal_timeline_status": "UNKNOWN_NO_GOAL_MINUTES",
    }
    for root, payload in (
        (global_root, {"competition_id": "ENG_L2", "matches": [dataset_match]}),
        (api_root, {"competition_id": "ENG_L2", "matches": [api_match]}),
        (openfootball_root, {"competition_id": "ENG_L2", "matches": [openfootball_match]}),
    ):
        (root / "2025-2026.json").write_text(json.dumps(payload), encoding="utf-8")

    loaded = _load_matches(data / "openligadb", "ENG_L2")
    assert len(loaded) == 1
    assert loaded[0]["source_provider"] == "Football Charts Open Dataset"
    assert loaded[0]["goal_minutes"] == [12, 55, 88]

    history = load_history_matches(data / "openligadb", "ENG_L2")
    assert len(history) == 1
    assert history[0]["competition_id"] == "ENG_L2"
