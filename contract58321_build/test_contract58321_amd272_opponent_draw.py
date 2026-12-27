from contract58321_opponent_strength import asof_team_table, attach_opponent_strength
from contract58321_strength_draw_audit import goal_timeline_metrics


def match(mid, day, hid, aid, hg, ag):
    return {"match_id":mid,"kickoff":f"2026-12-{day:02d}T12:00:00Z",
            "finished":True,"home_team":{"id":hid},"away_team":{"id":aid},
            "full_time_score":{"home":hg,"away":ag}}


def test_opponent_strength_uses_only_completed_matches_before_cutoff():
    rows=[]
    for i in range(1,7):
        rows.append(match(i,i,1,2,2,0))
    rows.append(match(99,20,2,1,0,9))  # future relative to cutoff; must not leak
    table=asof_team_table(rows,"2026-12-10T00:00:00Z")
    assert table["status"]=="VERIFIED_DERIVED"
    assert table["ratings"]["1"]["points_per_match"]==3
    assert table["ratings"]["2"]["points_per_match"]==0
    assert "99" not in table["source_match_ids"]


def test_opponent_strength_is_unknown_below_minimum_history():
    table=asof_team_table([match(1,1,1,2,1,0)],"2026-12-10T00:00:00Z")
    assert table["status"]=="UNKNOWN_INSUFFICIENT_PRIOR_LEAGUE_DATA"


def test_goal_timeline_derives_equalizer_and_late_equalizer_without_chance_claims():
    rows=[{"match_id":"g1","venue":"home","goals_for":2,"goals_against":2,
           "goal_events":[
             {"scoreTeam1":1,"scoreTeam2":0,"matchMinute":10},
             {"scoreTeam1":1,"scoreTeam2":1,"matchMinute":30},
             {"scoreTeam1":1,"scoreTeam2":2,"matchMinute":70},
             {"scoreTeam1":2,"scoreTeam2":2,"matchMinute":88},
           ]}]
    got=goal_timeline_metrics(rows)
    assert got["complete_timelines"]==1
    assert got["observed_equalizer_events_per_match"]==1
    assert got["late_equalizer_events_per_match_75_plus"]==1
    assert got["equalizer_conversion"]=="UNKNOWN_NO_CHANCE_DENOMINATOR"
    assert got["late_equalizer_hazard"]=="UNKNOWN_NO_EXPOSURE_TIME_OR_SURVIVAL_DENOMINATOR"


def test_incomplete_goal_timeline_is_not_imputed():
    rows=[{"match_id":"g2","venue":"home","goals_for":1,"goals_against":1,
           "goal_events":[]}]
    got=goal_timeline_metrics(rows)
    assert got["complete_timelines"]==0
    assert got["status"]=="UNKNOWN_NO_COMPLETE_GOAL_TIMELINES"
