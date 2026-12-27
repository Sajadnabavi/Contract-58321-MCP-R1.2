from football_charts_open_dataset import normalize_rows
from european_league_sources import normalize_openfootball


def test_open_dataset_imports_only_mapped_european_top_flights():
    rows=[
        {"country":"Austria","league_name":"Bundesliga","season":"2024-2025",
         "match_date":"2024-08-01","kickoff_utc":"2024-08-01T18:30:00Z",
         "home_team":"Team A","away_team":"Team B","ft_result":"2:1",
         "ht_result":"1:0","all_goal_times":"12,55,90"},
        {"country":"Austria","league_name":"2. Liga","season":"2024-2025",
         "match_date":"2024-08-01","kickoff_utc":"2024-08-01T18:30:00Z",
         "home_team":"Team C","away_team":"Team D","ft_result":"2:1"},
    ]
    got=normalize_rows(rows)
    assert set(got)=={"at"}
    match=got["at"]["matches"][0]
    assert match["finished"] is True
    assert match["full_time_score"]=={"home":2,"away":1}
    assert match["half_time_score"]=={"home":1,"away":0}
    assert match["goal_minutes"]==[12,55,90]
    assert match["timezone_verified"] is True
    assert match["t10_eligible"] is False
    assert match["source_license"]=="CC-BY-4.0"


def test_open_dataset_and_openfootball_share_stable_team_and_match_identity():
    fc=normalize_rows([{
        "country":"Austria","league_name":"Bundesliga","season":"2024-2025",
        "match_date":"2024-08-01","kickoff_utc":"2024-08-01T18:30:00Z",
        "home_team":"Sturm Graz","away_team":"RB Salzburg","ft_result":"1:3",
        "ht_result":"1:0","all_goal_times":"12,55,90",
    }])["at"]["matches"][0]
    of=normalize_openfootball({"matches":[{
        "date":"2024-08-01","team1":"Sturm Graz","team2":"RB Salzburg",
        "score":{"ft":[1,3]},
    }]},"at","at",2024,"https://source.example/at.1.json")["matches"][0]
    assert fc["match_id"]==of["match_id"]
    assert fc["home_team"]["id"]==of["home_team"]["id"]
    assert fc["away_team"]["id"]==of["away_team"]["id"]



def test_open_dataset_excludes_conflicting_duplicate_match_ids():
    base={
        "country":"Austria","league_name":"Bundesliga","season":"2024-2025",
        "match_date":"2024-08-01","kickoff_utc":"2024-08-01T18:30:00Z",
        "home_team":"Team A","away_team":"Team B","ht_result":"1:0",
    }
    got=normalize_rows([
        {**base,"ft_result":"2:1"},
        {**base,"ft_result":"3:1"},
    ])
    assert got["at"]["matches"]==[]
    assert got["at"]["duplicate_conflict_rows_excluded"]==1
