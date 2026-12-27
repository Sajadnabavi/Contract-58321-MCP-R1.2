from openfootball_europe_txt import parse_football_txt, DIR_CODES, WORLD_FILES


def test_openfootball_txt_reconstructs_complete_goal_side_score_states():
    source="""= France | Ligue 1 2025/26
▪ Matchday 1
Sat Aug 15 2025
  20:00  FC Lorient 4-0 (2-0) Stade Rennais FC
          (Bamba Dieng 5', Pablo Pagis 27', Bamba Dieng 67', Bamba Dieng 69')
  20:00  RC Strasbourg Alsace 0-1 (0-0) Paris FC
          (Ludovic Blas 90+1')
"""
    got=parse_football_txt(source,"FR","2025-26","https://source.example/fr1.txt")
    assert got["match_count"]==2
    first,second=got["matches"]
    assert first["full_time_score"]=={"home":4,"away":0}
    assert first["goal_timeline_status"]=="COMPLETE"
    assert first["goals"][-1]=={"matchMinute":69,"scoreTeam1":4,"scoreTeam2":0}
    assert second["goal_timeline_status"]=="COMPLETE"
    assert second["goals"]==[{"matchMinute":91,"scoreTeam1":0,"scoreTeam2":1}]
    assert first["kickoff"]=="2025-08-15T00:00:00Z"
    assert first["timezone_verified"] is False
    assert first["t10_eligible"] is False


def test_openfootball_txt_parses_v_separator_and_keeps_missing_timeline_unknown():
    source="""= Albania | Super League 2024/25
▪ Matchday 1
Sun Aug 18 2024
  20:00  KF Teuta Durrës v KF Bylis Ballsh 2-1 (1-1)
"""
    got=parse_football_txt(source,"AL","2024-25","https://source.example/al1.txt")
    match=got["matches"][0]
    assert match["home_team"]["name"]=="KF Teuta Durrës"
    assert match["away_team"]["name"]=="KF Bylis Ballsh"
    assert match["full_time_score"]=={"home":2,"away":1}
    assert match["goal_timeline_status"]=="UNKNOWN_NO_SCORER_TIMELINE"
    assert match["goals"]==[]


def test_openfootball_txt_parses_both_scorer_sides_and_stoppage_time():
    source="""= Kazakhstan | Premier League 2025
▪ Matchday 1
Sat Mar 1 2025
  15:00  FK Atyrau v FK Yelimay 2-1 (1-1)
          (Home One 10', Home Two 90+1'; Away One 80')
"""
    got=parse_football_txt(source,"KZ","2025","https://source.example/kz1.txt")
    events=got["matches"][0]["goals"]
    assert events==[
        {"matchMinute":10,"scoreTeam1":1,"scoreTeam2":0},
        {"matchMinute":80,"scoreTeam1":1,"scoreTeam2":1},
        {"matchMinute":91,"scoreTeam1":2,"scoreTeam2":1},
    ]


def test_openfootball_coverage_maps_all_47_europe_directories_and_israel_kazakhstan():
    assert len(DIR_CODES)==45
    assert WORLD_FILES["IL"]==["middle-east/israel/2023-24_il1.txt","middle-east/israel/2024-25_il1.txt"]
    assert len(WORLD_FILES["KZ"])==3



def test_source_mapping_covers_all_55_uefa_associations():
    import json
    from pathlib import Path
    catalog=json.loads((Path(__file__).parent/"data"/"uefa_top_flights.json").read_text(encoding="utf-8"))
    catalog_codes={row["association_code"] for row in catalog["associations"]}
    json_repo_codes={row["association_code"] for row in catalog["associations"] if row.get("openfootball_code")}
    available=set(DIR_CODES.values())|set(WORLD_FILES)|json_repo_codes
    assert len(catalog_codes)==55
    assert available==catalog_codes-{"BA","LI"}
    assert "BA" not in available and "LI" not in available
    liechtenstein=next(row for row in catalog["associations"] if row["association_code"]=="LI")
    assert liechtenstein.get("domestic_league_status")=="NO_DOMESTIC_LEAGUE"



def test_openfootball_txt_accepts_date_lines_with_time_timezone_and_venue_metadata():
    source="""= France | Ligue 1 2025/26
▪ Regular Season - 1
Fri Aug 15 20:45 UTC+2 @ Roazhon Park, Rennes, Att: 28360
  Rennes v Olympique Marseille 1-0 (0-0)
     (Ludovic Blas 90+1')
"""
    got=parse_football_txt(source,"FR","2025-26","https://source.example/fr1-full.txt")
    match=got["matches"][0]
    assert match["kickoff"]=="2025-08-15T00:00:00Z"
    assert match["local_kickoff_time"]=="20:45"
    assert match["goal_timeline_status"]=="COMPLETE"
    assert match["goals"]==[{"matchMinute":91,"scoreTeam1":1,"scoreTeam2":0}]



def test_nil_nil_is_a_complete_draw_state_without_scorer_metadata():
    source="""= Albania | Super League 2024/25
Sun Aug 18 2024
  KF Teuta Durrës v KF Bylis Ballsh 0-0 (0-0)
"""
    match=parse_football_txt(source,"AL","2024-25","https://source.example/al1.txt")["matches"][0]
    assert match["goal_timeline_status"]=="COMPLETE"
    assert match["goals"]==[]



def test_openfootball_txt_accepts_bracketed_scorer_lines_and_curly_apostrophes():
    source="""= Czech Republic | First League 2024/25
Sat Aug 10 2024
  Home FC 2-1 (1-0) Away FC
    [Home Scorer 12’, Home Scorer 90+2’; Away Scorer 70’]
"""
    match=parse_football_txt(source,"CZ","2024-25","https://source.example/cz1.txt")["matches"][0]
    assert match["goal_timeline_status"]=="COMPLETE"
    assert match["goals"]==[
        {"matchMinute":12,"scoreTeam1":1,"scoreTeam2":0},
        {"matchMinute":70,"scoreTeam1":1,"scoreTeam2":1},
        {"matchMinute":92,"scoreTeam1":2,"scoreTeam2":1},
    ]
