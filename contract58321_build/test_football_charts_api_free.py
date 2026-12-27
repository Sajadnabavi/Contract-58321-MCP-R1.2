from football_charts_api_free import normalize_results


def test_free_api_results_normalize_exact_utc_and_scores():
    payload={"league":"premier","source_url":"https://source.example",
             "matches":[
        {"id":1,"date":"2026-08-01","kickoff_utc":"2026-08-01T18:30:00Z",
         "homeTeam":"Arsenal","awayTeam":"Chelsea","score":"2:1",
         "ht_result":"1:0","goal_minutes":[12,55,90]},
        {"id":2,"date":"2026-08-02","kickoff_utc":"2026-08-02T18:30:00Z",
         "homeTeam":"Liverpool","awayTeam":"Everton","score":None},
    ]}
    got=normalize_results(payload,"EN","premier","2026-2027")
    assert got["match_count"]==1
    match=got["matches"][0]
    assert match["full_time_score"]=={"home":2,"away":1}
    assert match["half_time_score"]=={"home":1,"away":0}
    assert match["goal_minutes"]==[12,55,90]
    assert match["timezone_verified"] is True
    assert match["t10_eligible"] is False
    assert match["source_provider"]=="FootballChartsAPI"


def test_free_api_results_skip_unknown_timezone_and_bad_scores():
    payload={"matches":[
        {"date":"2026-08-01","time":"18:30","homeTeam":"A","awayTeam":"B","score":"1:0"},
        {"date":"2026-08-02","kickoff_utc":"2026-08-02T18:30:00Z",
         "homeTeam":"C","awayTeam":"D","score":"bad"},
    ]}
    got=normalize_results(payload,"EN","premier","2026-2027")
    assert got["match_count"]==1
    assert got["matches"][0]["timezone_verified"] is True
