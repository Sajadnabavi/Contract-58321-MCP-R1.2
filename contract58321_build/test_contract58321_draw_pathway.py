import pytest
from contract58321_draw_pathway import DrawPathwayError, build_draw_pathway_audit

def sample(prefix, venue, final=(1, 1)):
    rows=[]
    for i in range(5):
        team=10 if venue=="home" else 20
        opp=20 if venue=="home" else 10
        rows.append({
            "match_id":f"{prefix}-{i}", "source_id":f"src-{prefix}",
            "evidence_record_id":f"ev-{prefix}-{i}", "venue":venue,
            "events_complete":True, "team_id":team, "opponent_team_id":opp, "team_is_home":venue=="home",
            "goals_for":final[0], "goals_against":final[1],
            "events":[
                {"event_id":f"{prefix}-{i}-g1","minute":20,"team_id":team,"type":"goal","score_state_before":"level","score_state_after":"leading"},
                {"event_id":f"{prefix}-{i}-g2","minute":65,"team_id":opp,"type":"goal","score_state_before":"leading","score_state_after":"level"},
                {"event_id":f"{prefix}-{i}-s","minute":75,"team_id":team,"type":"substitution","score_home":1 if venue=="home" else 0,"score_away":0 if venue=="home" else 1},
            ]
        })
    return rows

def test_all_draw_routes_and_coach_states_are_extracted_without_fabricated_effect():
    run1_home = sample("r1h","home")
    run1_home[1]["venue"]="away"
    run1_home[1]["team_is_home"]=False
    out=build_draw_pathway_audit(
        run1_home_recent=run1_home, run1_away_recent=sample("r1a","away"),
        run2l_home_team_home=sample("r2h","home"), run2l_away_team_away=sample("r2a","away"))
    assert out["status"]=="VERIFIED_DERIVED_DESCRIPTIVE"
    assert out["run1"]["home"]["counts"]["lead_lost_to_draw"]==5
    assert out["run2l"]["away"]["counts"]["coach_changes_while_leading"]==5
    assert out["forecast_effect_status"].startswith("DESCRIPTIVE_ONLY")
    assert out["probability_override"] is False

def test_missing_event_state_is_not_silently_zero_filled():
    rows=sample("bad","home")
    rows[0]["events"][0].pop("score_state_before")
    rows[0]["events"][0].pop("score_state_after")
    out=build_draw_pathway_audit(
        run1_home_recent=rows, run1_away_recent=sample("r1a","away"),
        run2l_home_team_home=sample("r2h","home"), run2l_away_team_away=sample("r2a","away"))
    assert out["status"]=="PARTIAL"
    assert out["run1"]["home"]["status"]=="PARTIAL_SCORE_STATE_OR_FINAL_SCORE_COVERAGE"

def test_wrong_venue_and_missing_samples_fail_closed():
    with pytest.raises(DrawPathwayError):
        build_draw_pathway_audit(
            run1_home_recent=sample("r1h","away"), run1_away_recent=sample("r1a","away"),
            run2l_home_team_home=sample("r2h","away"), run2l_away_team_away=sample("r2a","away"))
    with pytest.raises(DrawPathwayError):
        build_draw_pathway_audit(
            run1_home_recent=sample("r1h","home")[:4], run1_away_recent=sample("r1a","away"),
            run2l_home_team_home=sample("r2h","home"), run2l_away_team_away=sample("r2a","away"))

def test_lost_lead_to_defeat_is_counted_at_match_level():
    rows=sample("loss","home",final=(1,1))
    rows[0]["goals_against"]=2
    rows[0]["events"].append({
        "event_id":"loss-0-winner","minute":88,"team_id":20,"type":"goal",
        "score_state_before":"level","score_state_after":"trailing"})
    out=build_draw_pathway_audit(
        run1_home_recent=rows, run1_away_recent=sample("r1a","away"),
        run2l_home_team_home=sample("r2h","home"), run2l_away_team_away=sample("r2a","away"))
    assert out["run1"]["home"]["counts"]["lead_lost_to_defeat"]==1
