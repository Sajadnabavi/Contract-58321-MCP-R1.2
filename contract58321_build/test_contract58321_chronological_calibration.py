from contract58321_chronological_calibration import build_examples, FEATURE_KEYS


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
