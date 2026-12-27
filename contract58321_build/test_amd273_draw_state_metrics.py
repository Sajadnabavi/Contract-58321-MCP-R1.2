from contract58321_chronological_calibration import _event_metrics


def test_draw_state_time_and_late_equalizer_hazard_are_numerically_consumed():
    events=[
        {"matchMinute":10,"scoreTeam1":1,"scoreTeam2":0},
        {"matchMinute":80,"scoreTeam1":1,"scoreTeam2":1},
        {"matchMinute":90,"scoreTeam1":2,"scoreTeam2":1},
    ]
    away=_event_metrics({"venue":"away","gf":1,"ga":2,"goals":events})
    assert away is not None
    assert abs(away["draw_time_fraction"]-(20/90))<1e-9
    assert abs(away["trailing_time_fraction"]-(70/90))<1e-9
    assert away["draw_recovery"]==1.0
    assert away["late_equalizers"]==1.0
    assert abs(away["late_equalizer_hazard"]-0.2)<1e-9


def test_draw_state_metrics_reject_incomplete_or_inconsistent_goal_timelines():
    incomplete=[{"matchMinute":10,"scoreTeam1":1,"scoreTeam2":0}]
    assert _event_metrics({"venue":"home","gf":2,"ga":1,"goals":incomplete}) is None
    bad_order=[
        {"matchMinute":20,"scoreTeam1":1,"scoreTeam2":0},
        {"matchMinute":10,"scoreTeam1":1,"scoreTeam2":1},
    ]
    assert _event_metrics({"venue":"home","gf":1,"ga":1,"goals":bad_order}) is None



def test_lead_protection_counts_each_distinct_lead_episode():
    events=[
        {"matchMinute":10,"scoreTeam1":1,"scoreTeam2":0},
        {"matchMinute":80,"scoreTeam1":1,"scoreTeam2":1},
        {"matchMinute":90,"scoreTeam1":2,"scoreTeam2":1},
    ]
    metrics=_event_metrics({"venue":"home","gf":2,"ga":1,"goals":events})
    assert metrics is not None
    assert metrics["lead_opportunity"]==2.0
    assert metrics["lead_loss_events"]==1.0
    assert metrics["lead_protected"]==1.0
